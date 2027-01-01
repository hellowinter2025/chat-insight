/**
 * CDN加载器 - 同时从多个CDN源加载资源
 * 
 * 这个脚本可以帮助网站同时尝试多个CDN源，保留第一个成功加载的资源，
 * 提高网站的可用性和加载速度。
 * 
 * @version 1.2.0
 * @author Craft AI Assistant
 * 
 * 更新说明:
 * - 增加更多备用CDN源
 * - 优化超时处理机制
 * - 添加本地资源回退方案
 * - 改进错误处理和用户提示
 */

/**
 * CDN加载器类
 */
class CdnLoader {
    /**
     * 创建一个新的CDN加载器实例
     * @param {Object} options - 配置选项
     * @param {number} [options.timeout=500] - 超时时间(毫秒)，此参数保留但不再使用
     * @param {Function} [options.onSuccess] - 成功加载时的回调函数
     * @param {Function} [options.onError] - 所有CDN都失败时的回调函数
     * @param {boolean} [options.showMask=true] - 是否显示加载遮罩层
     * @param {string} [options.maskText='资源加载中...'] - 遮罩层提示文字
     */
    constructor(options = {}) {
        // 保留timeout参数但不使用它
        this.timeout = options.timeout || 1800;
        this.onSuccess = options.onSuccess || (() => {});
        this.onError = options.onError || (() => {});
        this.loadedResources = new Set();
        this.pendingElements = new Map(); // 跟踪正在加载的元素
        this.showMask = options.showMask !== undefined ? options.showMask : true;
        this.maskText = options.maskText || '资源加载中...';
        this.loadingMask = null;
        this.activeLoadCount = 0; // 跟踪活跃的加载任务数量
        
        // 添加本地资源回退配置
        this.localFallbacks = {
            'bootstrap': '/static/vendor/bootstrap.min.css',
            'bootstrap-js': '/static/vendor/bootstrap.bundle.min.js',
            'chartjs': '/static/vendor/chart.min.js',
            'bootstrap-icons': '/static/vendor/bootstrap-icons.css'
        };
    }

    /**
     * 加载CSS资源
     * @param {Array<string>} urls - CDN URL列表
     * @param {Object} [attributes={}] - 要添加到link标签的属性
     * @returns {Promise<string>} - 成功加载的URL或错误
     */
    loadCSS(urls, attributes = {}, resourceName = null) {
        return new Promise((resolve, reject) => {
            if (!Array.isArray(urls) || urls.length === 0) {
                reject(new Error('URLs必须是非空数组'));
                return;
            }
            
            // 创建资源ID以避免重复加载
            const resourceId = urls.join('|');
            if (this.loadedResources.has(resourceId)) {
                resolve('资源已加载');
                return;
            }

            // 创建一个组ID来跟踪这一组链接
            const groupId = `css_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
            const elements = new Map();
            let isResolved = false;
            let failCount = 0;
            let processedUrls = [...urls];

            // 如果有本地回退资源，添加到URL列表末尾
            if (resourceName && this.localFallbacks[resourceName]) {
                processedUrls.push(this.localFallbacks[resourceName]);
            }

            console.log(`开始加载CSS资源: ${processedUrls.join(', ')}`);

            const timers = new Map();
            const failUrl = (url, reason) => {
                if (isResolved || !elements.has(url)) return;
                console.warn(`⚠️ CSS资源加载失败或超时: ${url}`, reason || 'timeout');
                failCount++;
                const link = elements.get(url);
                if (link && link.parentNode) link.parentNode.removeChild(link);
                elements.delete(url);
                this.pendingElements.delete(url);
                if (timers.has(url)) {
                    clearTimeout(timers.get(url));
                    timers.delete(url);
                }
                if (failCount === processedUrls.length && !isResolved) {
                    const errorMsg = `所有CDN资源加载失败: ${processedUrls.join(', ')}`;
                    const error = new Error(errorMsg);
                    this.onError(error);
                    reject(error);
                }
            };

            // 同时加载所有URL，并为每个资源设置超时，避免某个CDN长时间 pending 卡住整体回调。
            processedUrls.forEach((url, index) => {
                const link = document.createElement('link');
                link.rel = 'stylesheet';
                link.href = url;
                
                // 添加自定义属性
                for (const [key, value] of Object.entries(attributes)) {
                    link.setAttribute(key, value);
                }

                // 存储元素以便后续可能需要移除
                elements.set(url, link);
                this.pendingElements.set(url, { element: link, groupId });

                timers.set(url, setTimeout(() => failUrl(url, 'timeout'), this.timeout));

                link.onload = () => {
                    if (timers.has(url)) {
                        clearTimeout(timers.get(url));
                        timers.delete(url);
                    }
                    // 如果这是第一个成功加载的资源
                    if (!isResolved) {
                        isResolved = true;
                        console.log(`✅ CDN加载成功: ${url}`);
                        this.loadedResources.add(resourceId);
                        this.onSuccess(url);
                        
                        // 移除其他正在加载的元素
                        this.cleanupGroup(groupId, url);
                        
                        resolve(url);
                    } else {
                        // 如果已经有其他资源成功加载，移除这个元素
                        if (document.head.contains(link)) {
                            document.head.removeChild(link);
                        }
                        this.pendingElements.delete(url);
                    }
                };

                link.onerror = () => failUrl(url, 'error');

                document.head.appendChild(link);
            });
        });
    }

    /**
     * 清理同一组中的其他元素
     * @private
     */
    cleanupGroup(groupId, exceptUrl) {
        for (const [url, info] of this.pendingElements.entries()) {
            if (info.groupId === groupId && url !== exceptUrl) {
                const element = info.element;
                if (element.parentNode) {
                    element.parentNode.removeChild(element);
                }
                this.pendingElements.delete(url);
            }
        }
    }

    /**
     * 加载JavaScript资源
     * @param {Array<string>} urls - CDN URL列表
     * @param {Object} [attributes={}] - 要添加到script标签的属性
     * @returns {Promise<string>} - 成功加载的URL或错误
     */
    loadScript(urls, attributes = {}) {
        return new Promise((resolve, reject) => {
            if (!Array.isArray(urls) || urls.length === 0) {
                reject(new Error('URLs必须是非空数组'));
                return;
            }

            // 创建资源ID以避免重复加载
            const resourceId = urls.join('|');
            if (this.loadedResources.has(resourceId)) {
                resolve('资源已加载');
                return;
            }

            // 创建一个组ID来跟踪这一组脚本
            const groupId = `js_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`;
            const elements = new Map();
            let isResolved = false;
            let failCount = 0;
            const timers = new Map();
            const failUrl = (url, reason) => {
                if (isResolved || !elements.has(url)) return;
                console.warn(`CDN脚本加载失败或超时: ${url}`, reason || 'timeout');
                failCount++;
                const script = elements.get(url);
                if (script && script.parentNode) script.parentNode.removeChild(script);
                elements.delete(url);
                this.pendingElements.delete(url);
                if (timers.has(url)) {
                    clearTimeout(timers.get(url));
                    timers.delete(url);
                }
                if (failCount === urls.length && !isResolved) {
                    const error = new Error('所有CDN资源加载失败');
                    this.onError(error);
                    reject(error);
                }
            };

            // 同时加载所有URL，并为每个脚本设置超时，避免回调被 pending CDN 阻塞。
            urls.forEach(url => {
                const script = document.createElement('script');
                script.src = url;
                
                // 添加自定义属性
                for (const [key, value] of Object.entries(attributes)) {
                    script.setAttribute(key, value);
                }

                // 存储元素以便后续可能需要移除
                elements.set(url, script);
                this.pendingElements.set(url, { element: script, groupId });
                timers.set(url, setTimeout(() => failUrl(url, 'timeout'), this.timeout));

                script.onload = () => {
                    if (timers.has(url)) {
                        clearTimeout(timers.get(url));
                        timers.delete(url);
                    }
                    // 如果这是第一个成功加载的资源
                    if (!isResolved) {
                        isResolved = true;
                        console.log(`CDN加载成功: ${url}`);
                        this.loadedResources.add(resourceId);
                        this.onSuccess(url);
                        
                        // 移除其他正在加载的元素
                        this.cleanupGroup(groupId, url);
                        
                        resolve(url);
                    } else {
                        // 如果已经有其他资源成功加载，移除这个元素
                        if (document.body.contains(script)) {
                            document.body.removeChild(script);
                        }
                        this.pendingElements.delete(url);
                    }
                };

                script.onerror = () => failUrl(url, 'error');

                document.body.appendChild(script);
            });
        });
    }

    /**
     * 显示加载遮罩层
     * @private
     */
    showLoadingMask() {
        if (!this.showMask || this.loadingMask) return;

        this.loadingMask = document.createElement('div');
        this.loadingMask.id = 'cdn-loader-mask';
        this.loadingMask.style.cssText = `
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            background: rgba(255, 255, 255, 0.95);
            display: flex;
            justify-content: center;
            align-items: center;
            z-index: 999999;
            flex-direction: column;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            padding: 20px;
            box-sizing: border-box;
        `;

        const spinner = document.createElement('div');
        spinner.style.cssText = `
            width: 50px;
            height: 50px;
            border: 4px solid #f3f3f3;
            border-top: 4px solid #3498db;
            border-radius: 50%;
            animation: spin 1s linear infinite;
            flex-shrink: 0;
        `;

        const text = document.createElement('div');
        text.style.cssText = `
            margin-top: 20px;
            font-size: 16px;
            color: #333;
            text-align: center;
            max-width: 90vw;
            word-wrap: break-word;
        `;
        text.textContent = this.maskText;

        const style = document.createElement('style');
        style.textContent = `
            @keyframes spin {
                0% { transform: rotate(0deg); }
                100% { transform: rotate(360deg); }
            }
            @media (max-width: 768px) {
                #cdn-loader-mask {
                    padding: 15px;
                }
            }
            @media (max-width: 480px) {
                #cdn-loader-mask {
                    padding: 10px;
                }
            }
            @media (max-width: 320px) {
                #cdn-loader-mask .spinner-container {
                    width: 40px !important;
                    height: 40px !important;
                    border-width: 3px !important;
                }
                #cdn-loader-mask .text-container {
                    font-size: 14px !important;
                    margin-top: 15px !important;
                }
            }
        `;
        style.id = 'cdn-loader-mask-style';

        // 为spinner和text添加class以便媒体查询
        spinner.className = 'spinner-container';
        text.className = 'text-container';

        document.head.appendChild(style);
        this.loadingMask.appendChild(spinner);
        this.loadingMask.appendChild(text);
        document.body.appendChild(this.loadingMask);
    }

    /**
     * 隐藏加载遮罩层
     * @private
     */
    hideLoadingMask() {
        if (this.loadingMask && this.loadingMask.parentNode) {
            // 先移除遮罩层
            this.loadingMask.parentNode.removeChild(this.loadingMask);
            this.loadingMask = null;
            
            // 移除样式标签
            const style = document.getElementById('cdn-loader-mask-style');
            if (style && style.parentNode) {
                style.parentNode.removeChild(style);
            }

            // 使用requestAnimationFrame确保浏览器有时间进行重绘
            requestAnimationFrame(() => {
                // 触发一次布局更新，确保页面正常渲染
                document.body.offsetHeight;
            });
        }
    }

    /**
     * 批量加载多个资源
     * @param {Object} resources - 资源配置对象
     * @param {Array<{urls: Array<string>, type: string, attributes: Object}>} resources.items - 资源项
     * @returns {Promise<Array>} - 加载结果数组
     */
    loadResources(resources) {
        if (!resources || !Array.isArray(resources.items)) {
            return Promise.reject(new Error('无效的资源配置'));
        }

        const promises = resources.items.map(item => {
            if (item.type === 'css') {
                return this.loadCSS(item.urls, item.attributes || {});
            } else if (item.type === 'js') {
                return this.loadScript(item.urls, item.attributes || {});
            } else {
                return Promise.reject(new Error(`不支持的资源类型: ${item.type}`));
            }
        });

        return new Promise((resolve) => {
            // 显示遮罩层
            this.showLoadingMask();
            const maxWait = resources.maxWait || this.timeout + 1000;
            let finished = false;
            const finish = (results) => {
                if (finished) return;
                finished = true;
                clearTimeout(forceTimer);
                this.hideLoadingMask();
                resolve(results);
            };
            const forceTimer = setTimeout(() => {
                console.warn(`CDN加载超过 ${maxWait}ms，强制继续初始化页面`);
                finish([]);
            }, maxWait);

            Promise.allSettled(promises)
                .then(results => finish(results))
                .catch(error => {
                    console.warn('CDN加载异常，继续初始化页面', error);
                    finish([]);
                });
        });
    }
}

// 创建全局CDN加载器实例
window.cdnLoader = new CdnLoader({
    onSuccess: (url) => {
        console.log(`资源加载成功: ${url}`);
    },
    onError: (error) => {
        console.error(`资源加载错误: ${error.message}`);
    }
});

/**
 * 配置CDN资源
 * @param {Object} config - CDN配置对象
 * @returns {Promise} - 加载完成的Promise
 */
function configureCDN(config) {
    return window.cdnLoader.loadResources(config);
}