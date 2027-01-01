/*
 * Chat Insight 前端交互主脚本
 * 覆盖：仪表板、Moect / QCE 双直连同步、统计分析、年度报告、JSON 导出、数据库管理、实名与系统配置
 */
(function () {
    const charts = {};
    const chartSpecs = {};
    const state = {
        page: 'dashboard',
        eventsBound: false,
        users: [],
        moectConversations: [],
        moectSelected: new Set(),
        integrations: null,
        qceSessions: [],
        qceSelected: new Set(),
        qceLaunchPolling: false,
        exportCandidates: [],
        exportGroups: [],
        database: { table: null, columns: [], rows: [], page: 1, pages: 0, limit: 50, search: '' },
        userAutoSaveTimers: {},
        pollTimers: {}
    };

    const $ = (selector, root = document) => (root || document).querySelector(selector);
    const $$ = (selector, root = document) => Array.from((root || document).querySelectorAll(selector));
    const fmt = (value) => Number(value || 0).toLocaleString('zh-CN');
    const isDark = () => document.documentElement.getAttribute('data-bs-theme') === 'dark';

    async function api(url, options = {}) {
        const opts = Object.assign({}, options);
        opts.headers = Object.assign({}, opts.headers || {});
        const response = await fetch(url, opts);
        const contentType = response.headers.get('content-type') || '';
        const data = contentType.includes('application/json') ? await response.json() : await response.text();
        if (!response.ok) {
            const msg = (data && (data.message || data.error)) || `请求失败（HTTP ${response.status}）`;
            const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
            err.data = data;
            throw err;
        }
        return data;
    }

    function toast(message, type = 'success', duration) {
        const host = $('#toast-host');
        if (!host) return;
        const iconMap = { success: 'bi-check-circle-fill', error: 'bi-x-circle-fill', warning: 'bi-exclamation-triangle-fill', info: 'bi-info-circle-fill' };
        const node = document.createElement('div');
        node.className = `app-toast ${type}`;
        node.innerHTML = `<i class="bi ${iconMap[type] || iconMap.info}"></i><div class="toast-msg">${escapeHtml(message)}</div><button type="button" class="toast-close" aria-label="关闭"><i class="bi bi-x"></i></button>`;
        const remove = () => { if (node.parentNode) node.remove(); };
        node.querySelector('.toast-close').addEventListener('click', remove);
        host.appendChild(node);
        setTimeout(remove, duration || (type === 'error' ? 6000 : 3500));
    }

    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }
    function escapeAttr(value) { return escapeHtml(value).replace(/`/g, '&#96;'); }
    function safeDate(value, withTime = true) {
        if (!value) return '-';
        let date = new Date(value);
        if (Number.isNaN(date.getTime()) && typeof value === 'string') {
            date = new Date(value.replace(/-/g, '/').slice(0, 19));
        }
        if (Number.isNaN(date.getTime())) return String(value).slice(0, 19);
        return withTime ? date.toLocaleString('zh-CN', { hour12: false }) : date.toLocaleDateString('zh-CN');
    }
    function shortDate(value) { return safeDate(value, false); }
    function platformName(p) { return p === 'wechat' ? '微信' : p === 'qq' ? 'QQ' : (p || '未知'); }
    function platformBadge(p) {
        const cls = p === 'wechat' ? 'wechat' : p === 'qq' ? 'qq' : 'all';
        const icon = p === 'wechat' ? 'bi-wechat' : 'bi-tencent-qq';
        return `<span class="platform-badge ${cls}"><i class="bi ${icon}"></i>${platformName(p)}</span>`;
    }
    function messageTypeName(type) {
        return ({
            text: '文本', image: '图片', voice: '语音', video: '视频', file: '文件', system: '系统消息',
            emoji: '表情', face: '表情', link: '链接/卡片', location: '位置', quote: '引用消息',
            reply: '引用回复', chatrecord: '聊天记录', record: '聊天记录', hongbao: '红包',
            miniprogram: '小程序', live: '直播', appmsg: '应用消息', voip: '音视频通话', card: '名片',
            audio: '语音', forward: '转发记录', json: '卡片消息', other: '其他', unknown: '其他'
        })[type] || type || '未知';
    }

    // ------------------------------------------------------------ 主题与图表
    function setTheme(theme) {
        const next = theme === 'dark' ? 'dark' : 'light';
        document.documentElement.setAttribute('data-bs-theme', next);
        document.documentElement.setAttribute('data-theme', next);
        try { localStorage.setItem('chatAnalyzer.theme', next); } catch (e) {}
        const icon = $('#theme-toggle i');
        if (icon) icon.className = next === 'dark' ? 'bi bi-sun' : 'bi bi-moon-stars';
        rethemeCharts();
    }

    function baseChartOptions(withAxis = true) {
        const tick = isDark() ? '#94a3b8' : '#64748b';
        const grid = isDark() ? 'rgba(148,163,184,.12)' : 'rgba(100,116,139,.10)';
        const opts = {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: { position: 'bottom', labels: { color: tick, usePointStyle: true, boxWidth: 7, padding: 14, font: { size: 11.5, family: 'Inter, "Microsoft YaHei", sans-serif' } } },
                tooltip: { backgroundColor: isDark() ? '#1e293b' : '#0f172a', padding: 10, cornerRadius: 8, titleFont: { size: 12 }, bodyFont: { size: 12 } }
            }
        };
        if (withAxis) {
            opts.scales = {
                x: { ticks: { color: tick, font: { size: 11 } }, grid: { display: false } },
                y: { beginAtZero: true, ticks: { color: tick, font: { size: 11 } }, grid: { color: grid }, border: { display: false } }
            };
        }
        return opts;
    }

    function deepMerge(target, source) {
        const out = Object.assign({}, target);
        Object.keys(source || {}).forEach((k) => {
            const v = source[k];
            if (v && typeof v === 'object' && !Array.isArray(v) && target[k] && typeof target[k] === 'object' && !Array.isArray(target[k])) {
                out[k] = deepMerge(target[k], v);
            } else {
                out[k] = v;
            }
        });
        return out;
    }

    function renderChart(id, type, data, options = {}, withAxis = true) {
        const canvas = document.getElementById(id);
        if (!canvas || !window.Chart) return;
        const merged = deepMerge(baseChartOptions(withAxis), options);
        chartSpecs[id] = { type, data, options: merged, withAxis };
        if (charts[id]) charts[id].destroy();
        charts[id] = new Chart(canvas.getContext('2d'), { type, data, options: merged });
    }

    function rethemeCharts() {
        Object.keys(chartSpecs).forEach((id) => {
            if (!document.getElementById(id)) { delete chartSpecs[id]; if (charts[id]) { charts[id].destroy(); delete charts[id]; } return; }
            const spec = chartSpecs[id];
            renderChart(id, spec.type, spec.data, spec.options, spec.withAxis);
        });
    }

    function sidebarOpenOnMobile(open) {
        $('#app-sidebar')?.classList.toggle('open', open);
        $('#sidebar-backdrop')?.classList.toggle('show', open);
    }

    // ------------------------------------------------------------ 仪表板
    async function loadDashboard() {
        const [stats, users, ranking, typeData, platformData, hourly] = await Promise.all([
            api('/api/stats/basic'), api('/api/users'), api('/api/stats/ranking'),
            api('/api/stats/type-distribution'), api('/api/stats/platform-distribution'), api('/api/stats/hourly-pattern')
        ]);
        if ($('#total-messages')) $('#total-messages').textContent = fmt(stats.total_messages);
        if ($('#active-days')) $('#active-days').textContent = fmt(stats.active_days);
        if ($('#contacts-count')) $('#contacts-count').textContent = fmt(users.length);
        if ($('#text-messages')) $('#text-messages').textContent = fmt(stats.text_messages);
        if ($('#text-ratio') && stats.total_messages) {
            $('#text-ratio').textContent = `占总消息 ${(stats.text_messages / stats.total_messages * 100).toFixed(1)}%（仅 text 类型，不含引用回复）`;
        }

        const wxUsers = users.filter(u => u.platform === 'wechat').length;
        const qqUsers = users.filter(u => u.platform === 'qq').length;
        if ($('#contacts-sub')) $('#contacts-sub').textContent = `微信 ${fmt(wxUsers)} · QQ ${fmt(qqUsers)}`;

        const tbody = $('#ranking-table');
        if (tbody) {
            const maxCount = Math.max(...ranking.map(r => r.message_count || 0), 1);
            tbody.innerHTML = ranking.length ? ranking.map((item) => {
                const cls = item.rank === 1 ? 'r1' : item.rank === 2 ? 'r2' : item.rank === 3 ? 'r3' : '';
                const width = Math.max(3, Math.round(item.message_count / maxCount * 100));
                const plats = String(item.platforms || item.primary_platform || '').split('+').filter(Boolean);
                const badges = (plats.length ? plats : ['unknown']).map(p => platformBadge(p)).join('');
                return `<tr>
                    <td><span class="rank-medal ${cls}">${item.rank}</span></td>
                    <td><div class="fw-semibold">${escapeHtml(item.real_name)}</div><div class="mt-1 d-flex flex-wrap gap-1">${badges}</div></td>
                    <td><div class="fw-bold">${fmt(item.message_count)}</div><div class="bar-meter"><span style="width:${width}%"></span></div></td>
                    <td class="text-muted">${fmt(item.active_days)} 天</td>
                    <td><span class="badge badge-soft-primary">${fmt(item.avg_messages_per_day)}</span></td>
                </tr>`;
            }).join('') : '<tr><td colspan="5" class="text-center text-muted py-5">暂无数据，先去同步聊天数据吧</td></tr>';
        }

        // 24 小时柱状图
        const hours = (hourly || []).map(x => x.hour);
        const counts = (hourly || []).map(x => x.message_count);
        const peakIdx = counts.indexOf(Math.max(...counts, 0));
        if ($('#dash-peak-hour') && counts[peakIdx] > 0) {
            $('#dash-peak-hour').textContent = `最活跃时段：${hours[peakIdx]}:00（${fmt(counts[peakIdx])} 条）`;
        }
        renderChart('dash-hourly-chart', 'bar', {
            labels: hours.map(h => `${h}时`),
            datasets: [{
                label: '消息数', data: counts,
                backgroundColor: hours.map((h, i) => (i === peakIdx ? '#4f46e5' : (isDark() ? 'rgba(129,140,248,.42)' : 'rgba(99,102,241,.32)'))),
                hoverBackgroundColor: '#4f46e5', borderRadius: 6, borderSkipped: false
            }]
        }, { plugins: { legend: { display: false } } });

        // 平台占比
        const platColors = { wechat: '#10b981', qq: '#38bdf8' };
        const pLabels = platformData.map(x => platformName(x.platform));
        renderChart('platform-chart', 'doughnut', {
            labels: pLabels,
            datasets: [{ data: platformData.map(x => x.count), backgroundColor: platformData.map(x => platColors[x.platform] || '#6366f1'), borderWidth: 0, hoverOffset: 6 }]
        }, { cutout: '68%', plugins: { legend: { display: false } } }, false);
        const pTotal = platformData.reduce((s, x) => s + (x.count || 0), 0) || 1;
        if ($('#platform-breakdown')) {
            $('#platform-breakdown').innerHTML = platformData.map(x => {
                const pct = (x.count / pTotal * 100).toFixed(1);
                const color = platColors[x.platform] || '#6366f1';
                return `<div class="d-flex justify-content-between align-items-center p-2 rounded-3" style="background:var(--surface-2)">
                    <span class="small fw-semibold"><i class="bi bi-circle-fill me-2" style="color:${color};font-size:10px"></i>${platformName(x.platform)}</span>
                    <span class="small"><strong>${fmt(x.count)}</strong> <span class="text-muted ms-1">${pct}%</span></span>
                </div>`;
            }).join('');
        }
        if ($('#platform-summary')) $('#platform-summary').textContent = `共 ${platformData.length} 个平台`;

        // 类型分布
        const palette = ['#6366f1', '#10b981', '#f59e0b', '#06b6d4', '#ec4899', '#8b5cf6', '#f97316', '#64748b', '#14b8a6', '#ef4444', '#0ea5e9', '#a855f7', '#84cc16', '#eab308', '#94a3b8', '#d946ef', '#22d3ee', '#fb7185', '#60a5fa', '#34d399', '#fbbf24', '#a3a3a3'];
        renderChart('message-type-chart', 'doughnut', {
            labels: typeData.map(x => messageTypeName(x.type)),
            datasets: [{ data: typeData.map(x => x.count), backgroundColor: typeData.map((_, i) => palette[i % palette.length]), borderWidth: 0, hoverOffset: 5 }]
        }, { cutout: '56%', plugins: { legend: { position: 'right', labels: { boxWidth: 8, font: { size: 11 }, padding: 9 } } } }, false);
    }

    // ------------------------------------------------------------ 用户实名与配置
    async function loadUsers(forceFetch = true) {
        const tbody = $('#user-config-table');
        if (!tbody) return;
        if (forceFetch || !state.users.length) {
            tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4"><span class="spinner-border spinner-border-sm me-2"></span>加载用户列表…</td></tr>';
            state.users = await api('/api/users');
        }
        renderUsers();
    }

    function buildAvatar(user) {
        const avatarUrl = user.avatar_url || '';
        const initial = escapeHtml((user.real_name || user.nickname || '?').slice(0, 1));
        const color = user.platform === 'wechat' ? '#10b981' : '#0ea5e9';
        const canUseImage = avatarUrl.startsWith('/') || avatarUrl.startsWith('http://') || avatarUrl.startsWith('https://') || avatarUrl.startsWith('data:image/');
        if (canUseImage) {
            return `<img class="avatar-img" src="${escapeAttr(avatarUrl)}" alt="" loading="lazy" data-initial="${initial}" data-color="${color}" onerror="this.outerHTML='<span class=&quot;avatar-dot&quot; style=&quot;background:${color}&quot;>${initial}</span>'">`;
        }
        return `<span class="avatar-dot" style="background:${color}">${initial}</span>`;
    }

    function renderUsers() {
        const tbody = $('#user-config-table');
        if (!tbody) return;
        const users = state.users;
        const onlyActiveUsers = $('#filter-min-messages')?.checked ?? true;
        const showGroupUsers = $('#show-group-users')?.checked ?? false;
        const query = ($('#user-search')?.value || '').trim().toLowerCase();

        const filtered = users.filter((user) => {
            if (onlyActiveUsers && Number(user.message_count || 0) < 200) return false;
            if (!showGroupUsers && user.is_group_chat) return false;
            if (query) {
                const hay = `${user.real_name || ''} ${user.nickname || ''} ${user.identifier || ''}`.toLowerCase();
                if (!hay.includes(query)) return false;
            }
            return true;
        });

        const summary = $('#user-config-summary');
        if (summary) summary.textContent = `当前显示 ${fmt(filtered.length)} / ${fmt(users.length)} 个用户（群聊与实名会自动汇总到 JSON 导出）`;

        tbody.innerHTML = filtered.length ? filtered.map((user) => {
            return `<tr>
                <td><div class="user-cell">${buildAvatar(user)}<div><div class="fw-semibold small">${platformName(user.platform)}</div><div class="cell-sub">${user.is_group_chat ? '群聊 / 群组' : '个人会话'}</div></div></div></td>
                <td class="cell-ellipsis"><code class="text-muted d-block text-truncate" title="${escapeAttr(user.identifier)}">${escapeHtml(user.identifier)}</code></td>
                <td class="cell-ellipsis"><span class="d-block text-truncate" title="${escapeAttr(user.nickname || '')}">${escapeHtml(user.nickname || '-')}</span></td>
                <td class="text-end"><span class="badge badge-soft-muted">${fmt(user.message_count)}</span></td>
                <td><input class="form-control form-control-sm" value="${escapeAttr(user.real_name || '')}" data-user-name="${user.id}" data-original-name="${escapeAttr(user.real_name || '')}" placeholder="输入真实姓名自动保存"></td>
                <td><span class="badge badge-soft-muted" data-user-save-status="${user.id}">自动保存</span></td>
            </tr>`;
        }).join('') : '<tr><td colspan="6" class="text-center text-muted py-5">当前筛选条件下没有匹配的用户，试试调整右侧筛选开关</td></tr>';
    }

    async function saveUser(id, options = {}) {
        const input = document.querySelector(`[data-user-name="${id}"]`);
        const realName = input ? input.value.trim() : '';
        const status = document.querySelector(`[data-user-save-status="${id}"]`);
        if (!realName) {
            if (status) { status.className = 'badge text-bg-warning'; status.textContent = '不能为空'; }
            return;
        }
        if (status) { status.className = 'badge text-bg-info'; status.textContent = '保存中…'; }
        try {
            await api(`/api/users/${id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ real_name: realName }) });
            if (input) input.dataset.originalName = realName;
            const cached = state.users.find(u => String(u.id) === String(id));
            if (cached) cached.real_name = realName;
            if (status) { status.className = 'badge badge-soft-success'; status.textContent = '已保存 ✓'; }
            if (!options.silent) toast('联系人实名已保存');
            setTimeout(() => {
                if (status && status.textContent.startsWith('已保存')) { status.className = 'badge badge-soft-muted'; status.textContent = '自动保存'; }
            }, 2000);
        } catch (error) {
            if (status) { status.className = 'badge text-bg-danger'; status.textContent = '保存失败'; }
            throw error;
        }
    }

    function scheduleUserAutoSave(input) {
        const id = input.dataset.userName;
        const value = input.value.trim();
        const original = input.dataset.originalName || '';
        const status = document.querySelector(`[data-user-save-status="${id}"]`);
        clearTimeout(state.userAutoSaveTimers[id]);
        if (value === original) {
            if (status) { status.className = 'badge badge-soft-muted'; status.textContent = '无变化'; }
            return;
        }
        if (!value) {
            if (status) { status.className = 'badge text-bg-warning'; status.textContent = '不能为空'; }
            return;
        }
        if (status) { status.className = 'badge badge-soft-muted'; status.textContent = '等待自动保存…'; }
        state.userAutoSaveTimers[id] = setTimeout(() => {
            saveUser(id, { silent: true }).catch(error => toast(error.message, 'error'));
        }, 750);
    }

    async function parseQQRemark() {
        const remark = ($('#qq-remark-input')?.value || '').trim();
        if (!remark) return toast('请输入 QQ 备注名', 'warning');
        const result = await api('/api/parse/qq-remark', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ remark }) });
        const value = result.result?.real_name || result.result?.name || result.result?.resolved_name || remark;
        $('#parsed-name').textContent = value;
        $('#remark-result').hidden = false;
    }

    async function savePaths() {
        const payload = {
            wechat_data: ($('#wechat-path')?.value || '').trim(),
            qq_data: ($('#qq-path')?.value || '').trim(),
            moect_mcp: ($('#moect-mcp-path')?.value || '').trim(),
            moect_export: ($('#moect-export-path')?.value || '').trim(),
            qce_dir: ($('#qce-dir-path')?.value || '').trim(),
            qce_port: Number($('#qce-port-input')?.value || 40653)
        };
        const token = $('#qce-token-input');
        const clear = $('#qce-token-clear');
        if (clear?.checked) payload.qce_token = '';
        else if (token?.value.trim()) payload.qce_token = token.value.trim();
        const saved = await api('/api/config/paths', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        if (token) {
            token.value = '';
            token.placeholder = saved.paths.has_qce_token ? '已配置，留空沿用' : '自动读取 security.json';
        }
        if (clear) clear.checked = false;
        toast('路径与 QCE 配置已保存');
    }

    async function loadAIConfig() {
        if (!$('#ai-card')) return;
        try {
            const res = await api('/api/ai/config');
            const cfg = res.config || {};
            if ($('#ai-model') && cfg.model) $('#ai-model').value = cfg.model;
            if ($('#ai-base-url') && cfg.base_url) $('#ai-base-url').value = cfg.base_url;
            const badge = $('#ai-key-status');
            if (badge) {
                badge.className = cfg.has_api_key ? 'badge badge-soft-success' : 'badge badge-soft-muted';
                badge.textContent = cfg.has_api_key ? '已配置密钥' : '未配置密钥';
            }
            if ($('#ai-api-key')) $('#ai-api-key').placeholder = cfg.has_api_key ? `${cfg.api_key_masked}（留空保持不变）` : '输入 API Key';
        } catch (e) {
            if ($('#ai-key-status')) $('#ai-key-status').textContent = '读取失败';
        }
    }

    async function saveAIConfig() {
        const payload = {
            api_key: ($('#ai-api-key')?.value || '').trim(),
            model: ($('#ai-model')?.value || '').trim(),
            base_url: ($('#ai-base-url')?.value || '').trim()
        };
        await api('/api/ai/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        if ($('#ai-api-key')) $('#ai-api-key').value = '';
        toast('AI 配置已保存，生成报告时勾选“启用 AI”即可生效');
        await loadAIConfig();
    }

    async function cleanupDb() {
        const input = prompt('危险操作：此操作会删除数据库内全部聊天记录、联系人和导入历史。\n如确认继续，请输入“确认清空”四个字：');
        if (input !== '确认清空') {
            if (input !== null) toast('输入不一致，已取消清空操作', 'warning');
            return;
        }
        await api('/api/cleanup', { method: 'POST' });
        toast('数据库已清空');
        state.users = [];
        loadUsers(true).catch(() => {});
    }

    // ------------------------------------------------------------ 本地文件导入
    async function importData(platform) {
        const path = ($(`#import-${platform}-path`)?.value || '').trim();
        if (!path) return toast('请输入数据文件夹路径', 'warning');
        const box = $(`#${platform}-import-progress`);
        const bar = box.querySelector('.progress-bar');
        const text = box.querySelector('small');
        box.hidden = false; bar.style.width = '2%'; text.textContent = '正在启动解析任务…';
        const result = await api(`/api/import/${platform}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder_path: path }) });
        pollTaskProgress(result.task_id, box, () => {
            loadImportHistory();
            state.users = [];
        });
    }

    function pollTaskProgress(taskId, box, onDone, extraCompletedFields) {
        const bar = box.querySelector('.progress-bar');
        const text = box.querySelector('small');
        clearInterval(state.pollTimers[taskId]);
        state.pollTimers[taskId] = setInterval(async () => {
            try {
                const progress = await api(`/api/import/progress/${taskId}`);
                if (!progress || !progress.status) return;
                if (progress.status === 'running') {
                    bar.style.width = `${Math.max(2, progress.percentage || 0)}%`;
                    text.textContent = progress.message || `处理中 ${progress.percentage || 0}%`;
                } else if (progress.status === 'completed') {
                    clearInterval(state.pollTimers[taskId]);
                    bar.style.width = '100%';
                    bar.classList.remove('progress-bar-striped', 'progress-bar-animated');
                    text.textContent = progress.message || '任务完成';
                    toast(progress.message || '任务完成');
                    if (onDone) onDone(progress);
                } else if (progress.status === 'error') {
                    clearInterval(state.pollTimers[taskId]);
                    bar.classList.remove('progress-bar-striped', 'progress-bar-animated');
                    text.textContent = `失败：${progress.message || ''}`;
                    toast(progress.message || '任务失败', 'error');
                }
            } catch (error) {
                console.warn(error);
            }
        }, 1200);
    }

    async function loadImportHistory() {
        const tbody = $('#import-history-table');
        if (!tbody) return;
        try {
            const history = await api('/api/import/history');
            tbody.innerHTML = history.length ? history.map(record => `<tr>
                <td class="text-muted text-nowrap">${escapeHtml(safeDate(record.import_time))}</td>
                <td>${platformBadge(record.platform)}</td>
                <td><span class="text-truncate d-inline-block" style="max-width:320px" title="${escapeAttr(record.file_name || '')}">${escapeHtml(record.file_name || '-')}</span></td>
                <td>${escapeHtml(record.is_group_chat ? (record.group_name || '群聊') : (record.recognized_nickname || '未知'))}</td>
                <td class="text-end fw-semibold">${fmt(record.message_count)}</td>
                <td>${record.status === 'success' ? '<span class="badge badge-soft-success">成功</span>' : record.status === 'error' ? '<span class="badge text-bg-danger">失败</span>' : '<span class="badge text-bg-warning">进行中</span>'}</td>
            </tr>`).join('') : '<tr><td colspan="6" class="text-center text-muted py-4">暂无导入记录</td></tr>';
        } catch (error) {
            tbody.innerHTML = `<tr><td colspan="6" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
        }
    }

    // ------------------------------------------------------------ 第三方导出工具集成（Moect / QCE）
    function renderIntegrationCard(p) {
        const ready = Boolean(p.installed);
        const rows = [];
        if (p.id === 'qce') {
            rows.push(['当前使用目录', p.active_path || '未配置', true]);
            if (p.detected && p.detected !== p.active_path) rows.push(['自动检测到', p.detected, true]);
            rows.push(['Token / 端口', `${p.token_found ? 'Token 已就绪' : 'Token 待生成'} · 服务 ${p.port} · 本地桥接 ${p.bridge_port}`, false]);
        } else {
            rows.push(['MoectMCP.exe', p.active_path || '未配置', true]);
            if (p.detected && p.detected !== p.active_path) rows.push(['自动检测到', p.detected, true]);
            rows.push(['快照数据目录', p.data_dir || '未找到（请先在 Moect 中连接微信）', true]);
            rows.push(['导出批次目录', p.export_dir || '未设置（不影响直连）', true]);
        }
        const issues = (p.issues || []).map(msg => `<div class="ic-issue"><i class="bi bi-info-circle me-1"></i>${escapeHtml(msg)}</div>`).join('');
        const badge = ready
            ? '<span class="badge badge-soft-success">已检测到</span>'
            : '<span class="badge badge-soft-danger">未找到</span>';
        const icon = p.id === 'qce' ? 'bi-tencent-qq' : 'bi-wechat';
        return `
        <article class="integration-card ${ready ? 'is-ready' : 'is-missing'}">
            <div class="ic-head">
                <div class="ic-brand">
                    <span class="ic-icon ${p.id}"><i class="bi ${icon}"></i></span>
                    <div>
                        <div class="ic-name">${escapeHtml(p.name)} ${badge}</div>
                        <div class="ic-sub">用于 ${escapeHtml(p.platform_label)} · 第三方开源工具 · 作者 ${escapeHtml(p.author)}</div>
                    </div>
                </div>
                <div class="ic-links">
                    <a href="${escapeAttr(p.repo)}" target="_blank" rel="noopener"><i class="bi bi-github me-1"></i>项目主页</a>
                    <a href="${escapeAttr(p.releases)}" target="_blank" rel="noopener"><i class="bi bi-box-arrow-up-right me-1"></i>Releases 下载</a>
                    <a href="${escapeAttr(p.docs)}" target="_blank" rel="noopener"><i class="bi bi-book me-1"></i>集成说明</a>
                </div>
            </div>
            <p class="ic-desc">${escapeHtml(p.role)}</p>
            <div class="ic-rows">
                ${rows.map(([label, value, isPath]) => `
                    <div class="ic-row">
                        <span class="ic-row-label">${escapeHtml(label)}</span>
                        ${isPath ? `<code class="ic-row-val" title="${escapeAttr(value)}">${escapeHtml(value)}</code>` : `<span class="ic-row-val">${escapeHtml(value)}</span>`}
                    </div>`).join('')}
            </div>
            ${issues ? `<div class="ic-issues">${issues}</div>` : ''}
            <div class="ic-actions">
                <button class="btn btn-sm btn-outline-primary" data-action="integration-detect" data-platform="${escapeAttr(p.id)}"><i class="bi bi-magic me-1"></i>自动检测并填入</button>
                <button class="btn btn-sm btn-outline-secondary" data-action="integration-test" data-platform="${escapeAttr(p.id)}"><i class="bi bi-plug me-1"></i>测试连接</button>
                <button class="btn btn-sm btn-outline-secondary" data-action="integration-prompt" data-platform="${escapeAttr(p.id)}"><i class="bi bi-robot me-1"></i>复制 Agent 提示词</button>
                <a class="btn btn-sm btn-outline-secondary" href="${escapeAttr(p.releases)}" target="_blank" rel="noopener"><i class="bi bi-download me-1"></i>Releases 下载</a>
                <span class="ic-test-result small" id="ic-test-${escapeAttr(p.id)}"></span>
            </div>
            <details class="ic-prompt">
                <summary><i class="bi bi-robot me-1"></i>不会配置？复制这段提示词给 AI Agent，让它帮你安装并配置 ${escapeHtml(p.name)}</summary>
                <div class="small text-muted mt-2">把下面整段提示词粘贴给能执行本机命令的 AI Agent（WorkBuddy、Claude Code、Cursor 等），它会按你的实际路径完成检测、写配置与连通验证。提示词里已包含当前检测状态与 Releases 下载地址。</div>
                <pre class="ic-prompt-text" id="ic-prompt-${escapeAttr(p.id)}">${escapeHtml(p.prompt || '')}</pre>
                <div class="ic-prompt-actions">
                    <button class="btn btn-sm btn-outline-primary" data-action="integration-prompt" data-platform="${escapeAttr(p.id)}"><i class="bi bi-clipboard me-1"></i>复制提示词</button>
                    <a class="btn btn-sm btn-outline-secondary" href="${escapeAttr(p.releases)}" target="_blank" rel="noopener"><i class="bi bi-box-arrow-up-right me-1"></i>打开 ${escapeHtml(p.name)} Releases</a>
                </div>
            </details>
            <details class="ic-steps">
                <summary>使用步骤 · 接入方式 · 许可说明</summary>
                <ol>${(p.steps || []).map(s => `<li>${escapeHtml(s)}</li>`).join('')}</ol>
                <div class="small text-muted mt-2">${escapeHtml(p.integration || '')}</div>
                <div class="small text-muted mt-1">适配版本：${escapeHtml(p.tested_with || '')} · 许可：${escapeHtml(p.license || '')}。${escapeHtml(p.hint || '')}</div>
            </details>
        </article>`;
    }

    async function loadIntegrationStatus() {
        const host = $('#integration-status');
        const brief = $('#integration-brief');
        const moectHint = $('#moect-config-hint');
        const qceHint = $('#qce-config-hint');
        if (!host && !moectHint && !qceHint) return;
        const briefBadge = (name, ok) => ` <span class="badge ${ok ? 'badge-soft-success' : 'badge-soft-danger'}">${name} ${ok ? '已检测到' : '未找到'}</span>`;
        try {
            const data = await api('/api/integrations/status');
            state.integrations = data;
            const moect = data.platforms?.moect;
            const qce = data.platforms?.qce;
            if (brief && moect && qce) {
                brief.innerHTML = briefBadge('Moect', Boolean(moect.installed)) + briefBadge('QCE', Boolean(qce.installed));
            }
            if (host && moect && qce) {
                host.innerHTML = renderIntegrationCard(moect) + renderIntegrationCard(qce);
            }
            if (moectHint && moect) {
                moectHint.innerHTML = moect.installed
                    ? `<i class="bi bi-check-circle text-success me-1"></i>${moect.source === 'detected' ? '自动检测到：' : '已配置并检测到：'}<code>${escapeHtml(moect.active_path)}</code>${moect.source === 'detected' ? '（点击上方「自动检测安装位置」或保存后生效）' : ''}`
                    : `<i class="bi bi-exclamation-circle text-warning me-1"></i>未检测到 MoectMCP.exe，请先安装 <a href="${escapeAttr(moect.releases)}" target="_blank" rel="noopener">Moect</a> 并点击「自动检测安装位置」。`;
            }
            if (qceHint && qce) {
                const tokenText = qce.token_found ? ' · Token 已就绪' : ' · Token 启动 QCE 后生成';
                qceHint.innerHTML = qce.launcher_exists
                    ? `<i class="bi bi-check-circle text-success me-1"></i>${qce.source === 'detected' ? '自动检测到：' : '已配置并检测到：'}<code>${escapeHtml(qce.active_path)}</code>${qce.source === 'detected' ? '（点击上方「自动检测安装位置」或保存后生效）' : ''}${tokenText}`
                    : `<i class="bi bi-exclamation-circle text-warning me-1"></i>未检测到 QCE 安装目录（需包含 napimain.exe / launcher-user.bat），请先安装 <a href="${escapeAttr(qce.releases)}" target="_blank" rel="noopener">QQ Chat Exporter</a> 并点击「自动检测安装位置」。`;
            }
        } catch (error) {
            if (brief) brief.innerHTML = ' <span class="badge badge-soft-danger">检测失败</span>';
            if (host) host.innerHTML = `<div class="alert alert-danger py-2 small mb-0">集成状态检测失败：${escapeHtml(error.message)}</div>`;
        }
    }

    function toggleIntegrationGuide(button) {
        const guide = $('#integration-guide');
        if (!guide) return;
        const open = guide.hasAttribute('hidden');
        guide.hidden = !open;
        const label = button?.querySelector('span');
        if (label) label.textContent = open ? '收起指引' : '展开指引';
        const icon = button?.querySelector('i');
        if (icon) icon.className = open ? 'bi bi-chevron-up me-1' : 'bi bi-chevron-down me-1';
        if (button) button.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (open) loadIntegrationStatus();
    }

    async function runIntegrationDetect(platform) {
        const payload = { apply: true };
        if (platform) payload.platform = platform;
        const result = await api('/api/integrations/detect', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
        });
        const applied = result.applied || {};
        const inputMap = { moect_mcp: '#moect-mcp-path', moect_export: '#moect-export-path', qce_dir: '#qce-dir-path' };
        let filled = 0;
        Object.keys(applied).forEach((key) => {
            const input = inputMap[key] ? $(inputMap[key]) : null;
            if (input) { input.value = applied[key]; filled += 1; }
        });
        if (result.paths && window.APP_CONFIG) {
            window.APP_CONFIG.paths = Object.assign({}, window.APP_CONFIG.paths || {}, result.paths);
        }
        const detected = result.detected || {};
        const found = Boolean((detected.moect && detected.moect.exe) || (detected.qce && detected.qce.dir));
        if (Object.keys(applied).length) {
            toast(`已自动检测并写入配置：${Object.keys(applied).length} 项${filled ? '（表单已同步）' : ''}`);
        } else if (found) {
            toast('已检测到安装位置，当前配置有效无需改动', 'info');
        } else {
            toast('未检测到 Moect / QCE 安装，请先安装对应工具或在配置页手动填写路径', 'warning');
        }
        await loadIntegrationStatus();
        if ($('#moect-status')) loadMoectStatus();
        if ($('#qce-status')) loadQCEStatus();
    }

    async function copyText(text) {
        if (!text) return false;
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(text);
                return true;
            }
        } catch (error) { /* 降级到 execCommand */ }
        const area = document.createElement('textarea');
        area.value = text;
        area.setAttribute('readonly', 'readonly');
        area.style.position = 'fixed';
        area.style.top = '-1000px';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        let ok = false;
        try { ok = document.execCommand('copy'); } catch (error) { ok = false; }
        area.remove();
        return ok;
    }

    async function runIntegrationPrompt(platform) {
        const platforms = state.integrations?.platforms || {};
        const ids = platform ? [platform] : ['moect', 'qce'];
        const parts = [];
        ids.forEach((id) => {
            const item = platforms[id];
            const text = (item?.prompt || $(`#ic-prompt-${id}`)?.textContent || '').trim();
            if (text) parts.push(text);
        });
        if (!parts.length) { toast('尚未获取到提示词，请稍候重试', 'warning'); return; }
        const ok = await copyText(parts.join('\n\n' + '='.repeat(48) + '\n\n'));
        const label = platform ? (platforms[platform]?.name || platform) : 'Moect + QCE';
        if (ok) {
            toast(`已复制 ${label} 的 Agent 配置提示词，粘贴给 AI Agent 即可让它帮你配置`, 'success', 4500);
            const out = platform ? $(`#ic-test-${platform}`) : null;
            if (out) { out.className = 'ic-test-result small text-success'; out.textContent = '提示词已复制到剪贴板，可粘贴给 AI Agent。'; }
        } else {
            toast('复制失败，请展开「Agent 提示词」手动复制', 'error');
        }
    }

    async function runIntegrationTest(platform) {
        const out = $(`#ic-test-${platform}`);
        if (out) { out.className = 'ic-test-result small text-muted'; out.textContent = '测试中…'; }
        try {
            const res = await api('/api/integrations/test', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ platform })
            });
            const text = res.message + (res.hint ? ` ${res.hint}` : '');
            if (out) {
                out.className = `ic-test-result small ${res.ok ? 'text-success' : 'text-danger'}`;
                out.textContent = text;
            }
            toast(res.message, res.ok ? 'success' : 'warning', res.ok ? 3500 : 6000);
        } catch (error) {
            if (out) { out.className = 'ic-test-result small text-danger'; out.textContent = error.message; }
            toast(error.message, 'error');
        }
    }

    // ------------------------------------------------------------ 微信 Moect 直连
    async function loadMoectStatus() {
        const box = $('#moect-status');
        const exportsBox = $('#moect-exports');
        if (!box) return;
        try {
            const info = await api('/api/moect/status');
            const snap = info.snapshot || {};
            const local = info.local || {};
            const statusHtml = `<div class="status-grid">
                <div class="status-item"><span class="s-label">MCP 连接状态</span><span class="s-value">${info.available ? '<i class="dot green"></i>MCP 已连接' : '<i class="dot red"></i>MCP 未连接'}</span></div>
                <div class="status-item"><span class="s-label">快照数据来源</span><span class="s-value text-truncate" style="font-size:13px" title="${escapeAttr(snap.source || '-')}">${escapeHtml(snap.source || '-')}</span></div>
                <div class="status-item"><span class="s-label">快照导入时间</span><span class="s-value" style="font-size:12.5px">${escapeHtml(snap.imported_at || '-')}</span></div>
                <div class="status-item"><span class="s-label">本地微信数据</span><span class="s-value" style="font-size:13px">${fmt(local.wechat_sessions)} 会话 · ${fmt(local.wechat_messages)} 条</span></div>
            </div>` + (info.available ? '' : `<div class="alert alert-warning py-2 small mb-0">
                <div class="d-flex flex-wrap align-items-center gap-2">
                    <span class="flex-grow-1"><i class="bi bi-exclamation-triangle me-1"></i>未能连接 Moect MCP：${escapeHtml(info.error || '请确认 Moect 已安装并启动')}</span>
                    <button class="btn btn-sm btn-outline-primary" data-action="integration-detect" data-platform="moect"><i class="bi bi-magic me-1"></i>自动检测安装位置</button>
                    <a class="btn btn-sm btn-outline-secondary" href="https://github.com/mofan6/Moect/releases" target="_blank" rel="noopener">下载 Moect</a>
                </div>
                <div class="text-muted mt-1">当前检测路径：<code>${escapeHtml(info.exe || '未找到 MoectMCP.exe')}</code>${info.detected_exe && info.detected_exe !== info.exe ? ` · 自动检测：<code>${escapeHtml(info.detected_exe)}</code>` : ''} · 详细步骤见上方「第三方导出工具集成」。</div>
            </div>`);
            box.innerHTML = statusHtml;

            if (exportsBox) {
                const folders = info.exports || [];
                exportsBox.innerHTML = folders.length ? folders.map(folder => `
                    <div class="export-batch-item">
                        <div class="min-width-0">
                            <strong>${escapeHtml(folder.name)}</strong>
                            <div class="text-muted small text-truncate mt-1" style="max-width:680px">${fmt(folder.session_count)} 个会话 · 导出时间 ${escapeHtml(folder.exported_at || '未知')} · <code>${escapeHtml(folder.path)}</code></div>
                        </div>
                        <button class="btn btn-sm btn-outline-primary" data-action="moect-import-export" data-path="${escapeAttr(folder.path)}"><i class="bi bi-download me-1"></i>导入此批次</button>
                    </div>`).join('') : '<div class="text-muted small py-2"><i class="bi bi-folder-x me-1"></i>未发现 Moect 导出批次（不影响上方 MCP 直连同步）</div>';
            }
        } catch (error) {
            box.innerHTML = `<div class="alert alert-danger py-2 small mb-0">${escapeHtml(error.message)}</div>`;
        }
    }

    async function loadMoectConversations(silent = false) {
        const wrap = $('#moect-conversations');
        const tbody = $('#moect-conversation-table');
        if (!tbody) return;
        wrap.hidden = false;
        if (!silent || !state.moectConversations.length) {
            tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4"><span class="spinner-border spinner-border-sm me-2"></span>正在读取 Moect 快照会话…</td></tr>';
        }
        try {
            const data = await api('/api/moect/conversations');
            state.moectConversations = data.conversations || [];
            renderMoectConversations();
        } catch (error) {
            tbody.innerHTML = `<tr><td colspan="6" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
        }
    }

    function renderMoectConversations() {
        const tbody = $('#moect-conversation-table');
        if (!tbody) return;
        const q = ($('#moect-search')?.value || '').trim().toLowerCase();
        const categoryName = { friend: '好友', group: '群聊', official: '公众号', other: '其他' };
        const rows = state.moectConversations.filter(item => {
            if (!q) return true;
            return `${item.name || ''} ${item.session_id || ''}`.toLowerCase().includes(q);
        });
        tbody.innerHTML = rows.length ? rows.slice(0, 500).map(item => `
            <tr>
                <td><input type="checkbox" class="form-check-input" data-moect-session="${escapeAttr(item.session_id)}" ${state.moectSelected.has(item.session_id) ? 'checked' : ''}></td>
                <td><div class="fw-semibold">${escapeHtml(item.name)}</div><small class="text-muted">${escapeHtml(item.session_id)}</small></td>
                <td><span class="badge badge-soft-muted">${categoryName[item.category] || item.category || '-'}</span></td>
                <td class="text-muted text-nowrap small">${safeDate(item.last_message_at, false)}</td>
                <td><span class="${item.local_messages ? 'fw-semibold' : 'text-muted'}">${fmt(item.local_messages)}</span></td>
                <td class="text-muted small text-nowrap">${item.local_last ? escapeHtml(String(item.local_last).slice(0, 16)) : '-'}</td>
            </tr>`).join('') : '<tr><td colspan="6" class="text-center text-muted py-4">没有匹配的会话</td></tr>';
        updateMoectSelectedLabel();
    }

    function updateMoectSelectedLabel() {
        const label = $('#moect-selected-count');
        if (label) label.textContent = state.moectSelected.size ? `已勾选 ${state.moectSelected.size} 个会话` : '';
    }

    async function syncMoect(sessionIds, incremental = true) {
        const result = await api('/api/moect/sync', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_ids: sessionIds || null, incremental, workers: 12 })
        });
        const box = $('#moect-progress');
        box.hidden = false;
        box.querySelector('.progress-bar').classList.add('progress-bar-striped', 'progress-bar-animated');
        toast('Moect 同步任务已在后台启动');
        pollTaskProgress(result.task_id, box, () => {
            loadImportHistory();
            loadMoectStatus();
            loadMoectConversations(true);
        });
    }

    async function refreshMoectSnapshot() {
        toast('正在请求 Moect 刷新快照（需在 Moect 窗口中点击确认）…', 'info', 5000);
        const result = await api('/api/moect/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ timeout: 45 }) });
        toast(result.result && result.result.updated ? 'Moect 快照已更新' : 'Moect 快照已是最新');
        loadMoectStatus();
    }

    // ------------------------------------------------------------ QQ QCE 直连
    async function loadQCEStatus() {
        const box = $('#qce-status');
        if (!box) return;
        try {
            const info = await api('/api/qce/status');
            const openBtn = $('#qce-open-web');
            if (openBtn) openBtn.href = info.token_found ? info.web_url : info.web_url_plain;

            const selfInfo = info.self_info || {};
            const local = info.local || {};
            const serviceVal = info.running
                ? `<i class="dot green"></i>运行中 <span class="text-muted fw-normal small">${escapeHtml(info.version || '')}</span>`
                : '<i class="dot gray"></i>未启动';
            const onlineVal = info.online
                ? `<i class="dot green"></i>NapCat 在线 ${info.bridge_ok ? '<span class="badge badge-soft-success ms-1" style="font-size:11px">本地桥接就绪·不拉云端</span>' : ''}`
                : (info.running ? '<i class="dot amber"></i>未在线 / 待登录' : '<i class="dot gray"></i>离线');
            const accountVal = selfInfo.uin || selfInfo.uid
                ? `<span class="text-truncate" title="${escapeAttr(selfInfo.nick || '')}">${escapeHtml(selfInfo.nick || 'QQ用户')} (${escapeHtml(String(selfInfo.uin || selfInfo.uid))})</span>`
                : '<span class="text-muted">未登录</span>';
            const tokenVal = info.token_found
                ? '<i class="dot green"></i>Token 已就绪'
                : (info.running ? '<i class="dot amber"></i>等待生成 Token' : '<span class="text-muted">启动后自动生成</span>');

            box.innerHTML = `<div class="status-grid">
                <div class="status-item"><span class="s-label">QCE 服务（端口 ${info.port}）</span><span class="s-value">${serviceVal}</span></div>
                <div class="status-item"><span class="s-label">NapCat 连接</span><span class="s-value">${onlineVal}</span></div>
                <div class="status-item"><span class="s-label">当前登录 QQ</span><span class="s-value">${accountVal}</span></div>
                <div class="status-item"><span class="s-label">桌面 QQ 进程</span><span class="s-value">${info.qq_running ? '<i class="dot green"></i>正在运行' : '<i class="dot gray"></i>未运行'}</span></div>
                <div class="status-item"><span class="s-label">接口鉴权 Token</span><span class="s-value" style="font-size:12.5px">${tokenVal}</span></div>
                <div class="status-item"><span class="s-label">本地 QQ 数据库</span><span class="s-value" style="font-size:13px">${fmt(local.qq_users)} 会话 · ${fmt(local.qq_messages)} 条</span></div>
            </div>` +
            (info.auth_error ? `<div class="alert alert-warning py-2 px-3 small mb-2"><i class="bi bi-key me-1"></i>${escapeHtml(info.auth_error)}（请稍候或点击“刷新状态”）</div>` : '') +
            (info.online && !info.bridge_ok ? `<div class="alert alert-warning py-2 px-3 small mb-2"><i class="bi bi-shield-exclamation me-1"></i>本地桥接（端口 ${escapeHtml(String(info.bridge_endpoint || '40654'))}）尚未就绪，为避免拉取云端漫游暂不能同步，请稍候刷新状态或重启 QCE。</div>` : '') +
            (!info.running && !info.launcher_exists
                ? `<div class="alert alert-warning py-2 px-3 small mb-0">
                    <div class="d-flex flex-wrap align-items-center gap-2">
                        <span class="flex-grow-1"><i class="bi bi-exclamation-triangle me-1"></i>未检测到 QCE 安装目录，也没有发现运行中的 QCE 服务。请先安装第三方工具 QQ Chat Exporter（QCE），或点击自动检测重新定位。</span>
                        <button class="btn btn-sm btn-outline-primary" data-action="integration-detect" data-platform="qce"><i class="bi bi-magic me-1"></i>自动检测安装位置</button>
                        <a class="btn btn-sm btn-outline-secondary" href="https://github.com/shuakami/qq-chat-exporter/releases" target="_blank" rel="noopener">下载 QCE</a>
                    </div>
                    <div class="text-muted mt-1">当前检测路径：<code>${escapeHtml(info.qce_dir || '未配置')}</code>${info.detected_dir ? ` · 自动检测到：<code>${escapeHtml(info.detected_dir)}</code>` : ''} · 详细步骤见上方「第三方导出工具集成」。</div>
                </div>`
                : (!info.running
                    ? `<div class="alert alert-info py-2 px-3 small mb-0"><i class="bi bi-info-circle me-1"></i>QCE 尚未启动。点击右上角 <strong>“启动 QCE（接管 QQ）”</strong> 即可自动重启 QQ 并加载插件，首次启动后 QQ 若要求扫码/手机确认请完成一次登录。安装目录：<code>${escapeHtml(info.qce_dir)}</code></div>`
                    : (!info.qq_path ? `<div class="alert alert-warning py-2 px-3 small mb-0">未自动定位到 QQ.exe（当前检测到：${escapeHtml(info.qq_path || '无')}）</div>` : '')));

            if (info.online && !state.qceSessions.length) {
                loadQCESessions(true).catch(() => {});
            }
        } catch (error) {
            box.innerHTML = `<div class="alert alert-danger py-2 small mb-0">状态检测失败：${escapeHtml(error.message)}</div>`;
        }
    }

    async function launchQCE() {
        if (state.qceLaunchPolling) return;
        let result;
        try {
            result = await api('/api/qce/launch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kill_qq: false }) });
        } catch (err) {
            if (err.data && err.data.need_kill_qq) {
                const ok = confirm('检测到桌面 QQ 正在运行。\n\nQCE Framework 模式需要先完全退出当前 QQ，再通过 QCE 注入器重新启动 QQ（不会影响聊天记录，只是重启客户端）。\n\n确定现在关闭 QQ 并以 QCE 模式重启吗？');
                if (!ok) return;
                result = await api('/api/qce/launch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kill_qq: true }) });
            } else {
                throw err;
            }
        }

        toast(result.message || 'QCE 启动命令已发出', 'success', 6000);
        const box = $('#qce-progress');
        if (box) {
            box.hidden = false;
            const bar = box.querySelector('.progress-bar');
            bar.classList.add('progress-bar-striped', 'progress-bar-animated');
            bar.style.width = '25%';
            box.querySelector('small').textContent = '正在启动 QQ + QCE，等待服务与 Token 就绪（最长等待约 60 秒）…';
        }

        state.qceLaunchPolling = true;
        const startedAt = Date.now();
        const timer = setInterval(async () => {
            try {
                // 每次绕过浏览器缓存轮询最新状态（服务端有 4 秒短缓存）
                const info = await api('/api/qce/status?_=' + Date.now());
                const elapsed = Math.round((Date.now() - startedAt) / 1000);
                const bar = box?.querySelector('.progress-bar');
                const text = box?.querySelector('small');
                if (bar) bar.style.width = `${Math.min(95, 25 + elapsed)}%`;
                if (text) text.textContent = `等待 QCE 上线中… 已等待 ${elapsed}s · 服务${info.running ? '已监听端口' : '启动中'} · ${info.online ? 'NapCat 已在线' : '等待 QQ 登录/Token 就绪'}${!info.token_found ? '（Token 未生成）' : ''}`;
                if (info.online && info.token_found) {
                    clearInterval(timer);
                    state.qceLaunchPolling = false;
                    if (bar) { bar.style.width = '100%'; bar.classList.remove('progress-bar-striped', 'progress-bar-animated'); }
                    if (text) text.textContent = `QCE 已在线（${info.self_info?.nick || ''}），Token 已自动读取，可以开始同步消息！`;
                    toast('QCE 已成功连接 QQ，现在可以点击同步全部消息了！');
                    await loadQCEStatus();
                } else if (elapsed > 65) {
                    clearInterval(timer);
                    state.qceLaunchPolling = false;
                    if (text) text.textContent = '已等待超过 60 秒仍未在线：请检查 QQ 窗口是否需要扫码登录，完成后点击“刷新状态”。';
                    toast('请检查 QQ 窗口是否需要扫码或确认登录', 'warning', 6000);
                    loadQCEStatus();
                }
            } catch (e) { console.warn(e); }
        }, 3500);
    }

    async function loadQCESessions(force = false, silent = false) {
        const wrap = $('#qce-sessions-wrap');
        const tbody = $('#qce-session-table');
        if (!tbody) return;
        wrap.hidden = false;
        if (!silent) {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-4"><span class="spinner-border spinner-border-sm me-2"></span>正在通过 QCE 读取好友与群聊列表…</td></tr>';
        }
        try {
            const data = await api(`/api/qce/sessions?force=${force ? 1 : 0}`);
            state.qceSessions = data.sessions || [];
            renderQCESessions();
        } catch (error) {
            tbody.innerHTML = `<tr><td colspan="5" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
            if (!silent) toast(error.message, 'error');
        }
    }

    function filteredQCESessions() {
        const q = ($('#qce-session-search')?.value || '').trim().toLowerCase();
        const kind = $('#qce-kind-filter')?.value || 'all';
        return state.qceSessions.filter(s => {
            if (kind !== 'all' && s.kind !== kind) return false;
            if (q && !`${s.name || ''} ${s.identifier || ''} ${s.uin || ''}`.toLowerCase().includes(q)) return false;
            return true;
        });
    }

    function renderQCESessions() {
        const tbody = $('#qce-session-table');
        if (!tbody) return;
        const rows = filteredQCESessions();
        tbody.innerHTML = rows.length ? rows.slice(0, 1000).map(s => `
            <tr>
                <td><input type="checkbox" class="form-check-input" data-qce-session="${escapeAttr(s.key)}" ${state.qceSelected.has(s.key) ? 'checked' : ''}></td>
                <td>
                    <div class="fw-semibold">${escapeHtml(s.name)}</div>
                    <small class="text-muted">${s.kind === 'group' ? `群号 ${escapeHtml(s.identifier)}${s.member_count ? ' · ' + fmt(s.member_count) + ' 人' : ''}` : `QQ ${escapeHtml(String(s.uin || s.identifier))}`}</small>
                </td>
                <td><span class="badge ${s.kind === 'group' ? 'badge-soft-info' : 'badge-soft-primary'}">${s.kind === 'group' ? '群聊' : '好友'}</span></td>
                <td><span class="${s.local_messages ? 'fw-semibold' : 'text-muted'}">${fmt(s.local_messages)}</span></td>
                <td class="text-muted small text-nowrap">${s.local_last ? escapeHtml(String(s.local_last).slice(0, 16)) : '尚未同步'}</td>
            </tr>`).join('') : '<tr><td colspan="5" class="text-center text-muted py-4">没有匹配的会话（请确认 QCE 在线并已登录）</td></tr>';
        const label = $('#qce-selected-count');
        if (label) label.textContent = state.qceSelected.size ? `已勾选 ${state.qceSelected.size} 个会话（当前筛选 ${rows.length} 个）` : `共 ${state.qceSessions.length} 个会话`;
    }

    async function syncQCE(payload) {
        const incremental = $('#qce-incremental')?.checked ?? false;
        const body = Object.assign({ incremental, overlap_days: 3, workers: 4 }, payload);
        const result = await api('/api/qce/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const box = $('#qce-progress');
        box.hidden = false;
        const bar = box.querySelector('.progress-bar');
        bar.classList.add('progress-bar-striped', 'progress-bar-animated');
        bar.style.width = '2%';
        box.querySelector('small').textContent = 'QCE 同步任务已启动，正在从 NapCat 拉取消息…';
        toast('QCE 同步已在后台运行，你可以继续浏览其他页面（本任务期间请勿关闭服务）', 'info', 5000);
        pollTaskProgress(result.task_id, box, () => {
            loadImportHistory();
            loadQCEStatus();
            if (!$('#qce-sessions-wrap')?.hidden) loadQCESessions(false, true);
        });
    }

    // ------------------------------------------------------------ 统计分析
    async function loadAnalytics() {
        const [hourly, weekly] = await Promise.all([api('/api/stats/hourly-pattern'), api('/api/stats/weekly-pattern')]);
        renderChart('hourly-chart', 'bar', {
            labels: hourly.map(x => `${x.hour}时`),
            datasets: [{ label: '消息数量', data: hourly.map(x => x.message_count), backgroundColor: 'rgba(79,70,229,.68)', hoverBackgroundColor: '#4f46e5', borderRadius: 6 }]
        });
        renderChart('weekly-chart', 'bar', {
            labels: weekly.map(x => x.weekday_name),
            datasets: [{ label: '消息数量', data: weekly.map(x => x.message_count), backgroundColor: 'rgba(16,185,129,.68)', hoverBackgroundColor: '#10b981', borderRadius: 6 }]
        });

        const peakH = (hourly || []).slice().sort((a, b) => b.message_count - a.message_count)[0];
        const peakW = (weekly || []).slice().sort((a, b) => b.message_count - a.message_count)[0];
        const total = (hourly || []).reduce((s, x) => s + x.message_count, 0) || 1;
        const night = (hourly || []).filter(x => x.hour >= 23 || x.hour <= 5).reduce((s, x) => s + x.message_count, 0);
        if ($('#stat-peak-hour') && peakH) {
            $('#stat-peak-hour').textContent = `${peakH.hour}:00 – ${(peakH.hour + 1) % 24}:00`;
            $('#stat-peak-hour-count').textContent = `该时段共 ${fmt(peakH.message_count)} 条消息`;
        }
        if ($('#stat-peak-day') && peakW) {
            $('#stat-peak-day').textContent = peakW.weekday_name;
            $('#stat-peak-day-count').textContent = `累计 ${fmt(peakW.message_count)} 条消息`;
        }
        if ($('#stat-night-ratio')) $('#stat-night-ratio').textContent = `${(night / total * 100).toFixed(1)}%`;

        loadKeywords().catch(e => toast(e.message, 'error'));
    }

    async function loadKeywords() {
        const list = $('#keywords-list');
        if (!list) return;
        const method = $('#keyword-method')?.value || 'jieba';
        list.innerHTML = '<div class="text-center w-100 py-5 text-muted"><span class="spinner-border spinner-border-sm text-primary me-2"></span>正在统计高频词（首次分词可能需要几秒）…</div>';
        try {
            const keywords = await api(`/api/stats/keywords?method=${encodeURIComponent(method)}&limit=60`);
            const items = (keywords || []).slice(0, 50);
            const label = $('#keywords-count-label');
            if (label) label.textContent = `共展示 ${items.length} 个关键词 · 方式：${method === 'jieba' ? 'Jieba 分词' : '简单词频'}`;
            if (!items.length) {
                list.innerHTML = '<div class="text-muted text-center w-100 py-5">暂无可统计的文本关键词</div>';
                return;
            }
            const weights = items.map(k => Math.max(1, Number(k.count || k.weight || k.frequency || 1)));
            const maxW = Math.max(...weights);
            const minW = Math.min(...weights);
            const tones = [
                ['#eef2ff', '#4338ca'], ['#ecfeff', '#0e7490'], ['#ecfdf5', '#047857'],
                ['#fff7ed', '#c2410c'], ['#fdf2f8', '#be185d'], ['#f5f3ff', '#6d28d9']
            ];
            list.innerHTML = items.map((kw, i) => {
                const w = weights[i];
                const ratio = maxW === minW ? 1 : (Math.log(w + 1) - Math.log(minW + 1)) / Math.max(0.001, Math.log(maxW + 1) - Math.log(minW + 1));
                const size = (13 + ratio * 15).toFixed(1);
                const [bg, fg] = tones[i % tones.length];
                const count = kw.count || kw.weight || kw.frequency || w;
                return `<span class="kw-pill" style="font-size:${size}px;background:${bg};color:${fg}" title="词频权重：${fmt(count)}">${escapeHtml(kw.word || kw.name || '')}<small>${fmt(count)}</small></span>`;
            }).join('');
        } catch (error) {
            list.innerHTML = `<div class="text-danger text-center w-100 py-4">关键词分析失败：${escapeHtml(error.message)}</div>`;
        }
    }

    // ------------------------------------------------------------ 年度报告
    async function loadAnnual() {
        const yearEl = $('#year-selector');
        if (!yearEl) return;
        const year = yearEl.value;
        const container = $('#annual-report-content');
        container.innerHTML = '<div class="panel-card empty-state"><div><span class="spinner-border text-primary mb-3"></span><p class="mb-0">正在汇总 ' + escapeHtml(year) + ' 年数据…</p></div></div>';
        const data = await api(`/api/stats/annual?year=${encodeURIComponent(year)}`);
        const monthlyRaw = data.monthly_distribution || [];
        const monthlyMap = {};
        monthlyRaw.forEach(m => { monthlyMap[Number(m.month)] = Number(m.message_count || 0); });
        const months = Array.from({ length: 12 }, (_, i) => monthlyMap[i + 1] || 0);
        const monthLabels = Array.from({ length: 12 }, (_, i) => `${i + 1}月`);
        const avgMonthly = Math.round((data.total_messages || 0) / 12);
        const activeRate = (data.total_messages / 365 * 100).toFixed(0);
        const peakMonthIdx = months.indexOf(Math.max(...months));

        container.innerHTML = `
            ${data.total_messages === 0 ? `<div class="alert alert-info mb-4"><i class="bi bi-info-circle me-2"></i>${escapeHtml(year)} 年暂无聊天消息记录，可在上方切换到其他年份查看。</div>` : ''}
            <section class="kpi-grid">
                <article class="kpi-card"><div class="kpi-top"><span class="kpi-label">${escapeHtml(data.year)} 年消息总量</span><div class="kpi-icon indigo"><i class="bi bi-chat-square-text-fill"></i></div></div><div class="kpi-value">${fmt(data.total_messages)}</div><div class="kpi-foot"><span>${data.total_messages ? `折合日均约 ${fmt(Math.round(data.total_messages / 365))} 条` : '全年无记录'}</span></div></article>
                <article class="kpi-card"><div class="kpi-top"><span class="kpi-label">年度活跃联系人</span><div class="kpi-icon emerald"><i class="bi bi-people-fill"></i></div></div><div class="kpi-value">${fmt(data.active_users)}</div><div class="kpi-foot"><span>本年有过消息往来的会话</span></div></article>
                <article class="kpi-card"><div class="kpi-top"><span class="kpi-label">年度活跃天数</span><div class="kpi-icon sky"><i class="bi bi-fire"></i></div></div><div class="kpi-value">${fmt(data.active_days)}</div><div class="kpi-foot"><span>占全年天数 ${(data.active_days / 365 * 100).toFixed(1)}%</span></div></article>
                <article class="kpi-card"><div class="kpi-top"><span class="kpi-label">月均消息 / 最旺月</span><div class="kpi-icon amber"><i class="bi bi-graph-up-arrow"></i></div></div><div class="kpi-value">${fmt(avgMonthly)}</div><div class="kpi-foot"><span>${months[peakMonthIdx] ? `${peakMonthIdx + 1} 月最活跃（${fmt(months[peakMonthIdx])} 条）` : '暂无月度峰值'}</span></div></article>
            </section>
            <section class="panel-card mt-4">
                <div class="panel-header"><h2><span class="panel-title-icon"><i class="bi bi-graph-up"></i></span>${escapeHtml(data.year)} 年月度消息趋势</h2><span class="text-muted small">按月聚合（覆盖索引毫秒级计算）</span></div>
                <div class="chart-box tall"><canvas id="monthly-trend-chart"></canvas></div>
            </section>
            <section class="panel-card mt-4">
                <div class="panel-header"><h2>月度明细</h2></div>
                <div class="table-responsive">
                    <table class="table table-hover align-middle mb-0">
                        <thead><tr><th>月份</th>${monthLabels.map(m => `<th class="text-end">${m}</th>`).join('')}</tr></thead>
                        <tbody><tr><td class="fw-semibold">消息数</td>${months.map(v => `<td class="text-end ${v ? 'fw-semibold' : 'text-muted'}">${fmt(v)}</td>`).join('')}</tr></tbody>
                    </table>
                </div>
            </section>`;
        renderChart('monthly-trend-chart', 'bar', {
            labels: monthLabels,
            datasets: [
                { type: 'line', label: '趋势', data: months, borderColor: '#06b6d4', backgroundColor: 'transparent', tension: .35, borderWidth: 2.5, pointRadius: 3, order: 1 },
                { type: 'bar', label: '消息数量', data: months, backgroundColor: 'rgba(79,70,229,.32)', hoverBackgroundColor: 'rgba(79,70,229,.75)', borderRadius: 8, order: 2 }
            ]
        });
    }

    // ------------------------------------------------------------ JSON 导出
    function exportQuery() {
        const platform = $('#export-platform')?.value || 'all';
        const minMessages = Number($('#export-min-messages')?.value || 200);
        return `platform=${encodeURIComponent(platform)}&min_messages=${encodeURIComponent(minMessages)}`;
    }
    function exportMode() { return $('#export-mode')?.value || 'private'; }
    function selectedExportGroupKeys() { return $$('[data-export-group-key]:checked').map(input => input.dataset.exportGroupKey); }
    function saveSelectedExportGroups() {
        try { localStorage.setItem('chatAnalyzer.selectedExportGroupKeys', JSON.stringify(selectedExportGroupKeys())); } catch (e) {}
    }
    function loadSelectedExportGroupKeys() {
        try { return JSON.parse(localStorage.getItem('chatAnalyzer.selectedExportGroupKeys') || '[]'); } catch (e) { return []; }
    }

    async function loadExportCandidates() {
        const privateSection = $('#private-export-section');
        const groupSection = $('#group-export-section');
        const isGroupMode = exportMode() === 'group';
        if (privateSection) privateSection.hidden = isGroupMode;
        if (groupSection) groupSection.hidden = !isGroupMode;

        if (isGroupMode) {
            const tbody = $('#export-groups-table');
            if (!tbody) return;
            tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4">正在统计群聊候选…</td></tr>';
            const result = await api(`/api/export/group-candidates?${exportQuery()}`);
            state.exportGroups = result.groups || [];
            renderExportGroups();
        } else {
            const tbody = $('#export-candidates-table');
            if (!tbody) return;
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-4">正在计算私聊候选…</td></tr>';
            const result = await api(`/api/export/candidates?${exportQuery()}`);
            state.exportCandidates = result.candidates || [];
            renderExportCandidates();
        }
    }

    function renderExportCandidates() {
        const tbody = $('#export-candidates-table');
        if (!tbody) return;
        const q = ($('#export-cand-search')?.value || '').trim().toLowerCase();
        const candidates = state.exportCandidates.filter(c => !q || `${c.display_name || ''} ${c.person_key || ''}`.toLowerCase().includes(q));
        const summary = $('#export-candidates-summary');
        if (summary) summary.textContent = `当前阈值下共 ${fmt(state.exportCandidates.length)} 个候选用户${q ? `，筛选后显示 ${fmt(candidates.length)} 个` : ''}`;
        tbody.innerHTML = candidates.length ? candidates.map(c => {
            const platforms = (c.platforms || []).map(item => `${platformBadge(item.platform)} <small class="text-muted me-2">${fmt(item.message_count)}</small>`).join(' ');
            return `<tr>
                <td class="fw-semibold">${escapeHtml(c.display_name || c.person_key)}</td>
                <td class="text-end fw-bold">${fmt(c.total_messages)}</td>
                <td class="text-end text-muted">${fmt(c.max_platform_messages)}</td>
                <td>${platforms}</td>
                <td class="text-end"><button class="btn btn-sm btn-outline-primary" data-action="export-person" data-person-key="${escapeAttr(c.person_key || c.display_name)}" title="单独导出此人"><i class="bi bi-download"></i></button></td>
            </tr>`;
        }).join('') : '<tr><td colspan="5" class="text-center text-muted py-4">当前筛选下没有匹配的候选用户</td></tr>';
    }

    function renderExportGroups() {
        const tbody = $('#export-groups-table');
        if (!tbody) return;
        const q = ($('#export-group-search')?.value || '').trim().toLowerCase();
        const groups = state.exportGroups.filter(g => !q || `${g.display_name || ''} ${g.chat_name || ''}`.includes(q));
        const summary = $('#export-groups-summary');
        if (summary) summary.textContent = `共 ${fmt(state.exportGroups.length)} 个群聊可导出${q ? `，当前筛选 ${fmt(groups.length)} 个` : ''}（勾选状态会自动记忆）`;
        const rememberedKeys = new Set(loadSelectedExportGroupKeys());
        tbody.innerHTML = groups.length ? groups.map(group => {
            const range = `${shortDate(group.first_message_at)} ~ ${shortDate(group.last_message_at)}`;
            const checked = rememberedKeys.has(group.group_key) ? 'checked' : '';
            return `<tr>
                <td><input class="form-check-input" type="checkbox" data-export-group-key="${escapeAttr(group.group_key)}" ${checked}></td>
                <td class="fw-semibold">${escapeHtml(group.display_name || group.chat_name)}</td>
                <td>${platformBadge(group.platform)}</td>
                <td class="text-end">${fmt(group.message_count)}</td>
                <td class="text-end text-muted">${fmt(group.sender_count)}</td>
                <td class="text-muted small text-nowrap">${escapeHtml(range)}</td>
            </tr>`;
        }).join('') : '<tr><td colspan="6" class="text-center text-muted py-4">当前筛选下没有可导出的群聊</td></tr>';
    }

    async function exportJson(personKey = null) {
        const mode = personKey ? 'private' : exportMode();
        const remoteToken = ($('#export-remote-token')?.value || '').trim();
        if (remoteToken) { try { localStorage.setItem('chatAnalyzer.remoteToken', remoteToken); } catch (e) {} }
        const payload = {
            export_mode: mode,
            platform: $('#export-platform')?.value || 'all',
            min_messages: Number($('#export-min-messages')?.value || 200),
            output_dir: ($('#export-output-dir')?.value || 'exports').trim(),
            remote_ai: {
                enabled: $('#export-remote-ai')?.checked || false,
                url: ($('#export-remote-url')?.value || '').trim(),
                token: remoteToken
            }
        };
        if (personKey) payload.person_key = personKey;
        if (!personKey && mode === 'group') {
            saveSelectedExportGroups();
            payload.group_keys = selectedExportGroupKeys();
            if (!payload.group_keys.length) return toast('请先勾选要导出的群聊', 'warning');
        }
        const progressBox = $('#export-progress');
        const bar = progressBox?.querySelector('.progress-bar');
        const text = progressBox?.querySelector('small');
        if (progressBox && bar && text) {
            progressBox.hidden = false;
            bar.style.width = '2%';
            bar.classList.add('progress-bar-striped', 'progress-bar-animated');
            text.textContent = '正在启动导出任务…';
        }
        $('#export-summary').textContent = personKey ? `正在导出：${personKey}` : '导出任务启动中…';
        $('#export-result').hidden = true;
        const started = await api('/api/export/json', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        const timer = setInterval(async () => {
            try {
                const progress = await api(`/api/export/progress/${started.task_id}`);
                const percent = progress.percentage || 0;
                if (bar) bar.style.width = `${Math.max(2, percent)}%`;
                if (text) text.textContent = `${progress.message || '导出中'}（${percent}%）`;
                if (progress.status === 'completed') {
                    clearInterval(timer);
                    if (bar) { bar.style.width = '100%'; bar.classList.remove('progress-bar-striped', 'progress-bar-animated'); }
                    renderExportResult(progress.result || {});
                    toast('JSON 导出完成');
                } else if (progress.status === 'error') {
                    clearInterval(timer);
                    $('#export-summary').textContent = '导出失败';
                    toast(`导出失败：${progress.message}`, 'error');
                }
            } catch (error) {
                clearInterval(timer);
                toast(error.message, 'error');
            }
        }, 800);
    }

    function renderExportResult(result) {
        const files = result.files || [];
        $('#export-summary').className = 'badge badge-soft-success';
        $('#export-summary').textContent = `已导出 ${fmt(result.file_count || files.length)} 个文件`;
        const resultBox = $('#export-result');
        resultBox.hidden = false;
        let remoteHtml = '';
        if (result.remote_ai) {
            const remote = result.remote_ai;
            const uploads = remote.uploads || [];
            remoteHtml = `<hr style="border-color:var(--primary-border)"><strong>远程 AI 上传：</strong>成功 ${fmt(remote.uploaded_count || 0)} / ${fmt(remote.file_count || uploads.length)} 个文件<br>` +
                (uploads.length ? `<ul class="mb-0 mt-2 small ps-3">${uploads.slice(0, 20).map(item => `<li class="mb-1">${escapeHtml(item.file_name || '-')}：${item.status === 'success' ? `任务 <code>${escapeHtml(item.task_id || '')}</code>` : `<span class="text-danger">失败：${escapeHtml(item.message || '')}</span>`}</li>`).join('')}</ul>` : '');
        }
        resultBox.innerHTML = `<div class="mb-1">输出目录：<strong class="user-select-all">${escapeHtml(result.export_dir || '')}</strong></div><div>索引文件：<strong class="user-select-all">${escapeHtml(result.index_file || '-')}</strong></div>${remoteHtml}`;
        $('#export-files-table').innerHTML = files.length ? files.map(file => `<tr><td><code class="small">${escapeHtml(file.file_name)}</code></td><td class="fw-semibold">${escapeHtml(file.display_name || file.person_key)}</td><td class="text-end">${fmt(file.message_count)}</td><td class="text-muted small">${escapeHtml((file.platforms || []).map(platformName).join(', ') || '-')}</td></tr>`).join('') : '<tr><td colspan="4" class="text-center text-muted py-4">没有生成文件</td></tr>';
    }

    // ------------------------------------------------------------ 数据库管理
    async function loadDatabaseTables() {
        const list = $('#database-table-list');
        if (!list) return;
        try {
            const result = await api('/api/database/tables');
            const tables = result.tables || [];
            list.innerHTML = tables.length ? tables.map(table => `
                <button type="button" class="history-report-item database-table-item ${state.database.table === table.name ? 'active' : ''}" data-action="database-select-table" data-table="${escapeAttr(table.name)}">
                    <span class="text-truncate"><strong>${escapeHtml(table.label)}</strong><small class="d-block text-truncate">${escapeHtml(table.name)} · ${fmt(table.row_count)} 行</small></span>
                    <i class="bi bi-chevron-right text-muted"></i>
                </button>`).join('') : '<div class="empty-state compact">暂无可管理数据表</div>';
            if (!state.database.table && tables.length) {
                await loadDatabaseRows(tables[0].name, 1);
            }
        } catch (e) {
            list.innerHTML = `<div class="text-danger small p-2">${escapeHtml(e.message)}</div>`;
        }
    }

    async function loadDatabaseRows(table = state.database.table, page = state.database.page) {
        if (!table) return loadDatabaseTables();
        state.database.table = table;
        state.database.page = Math.max(1, page);
        state.database.limit = Number($('#database-limit')?.value || state.database.limit || 50);
        state.database.search = $('#database-search')?.value || '';
        const url = `/api/database/${encodeURIComponent(table)}/rows?page=${state.database.page}&limit=${state.database.limit}&search=${encodeURIComponent(state.database.search)}`;
        const result = await api(url);
        state.database.columns = result.columns || [];
        state.database.rows = result.rows || [];
        state.database.pages = result.pagination?.pages || 0;
        $$('.database-table-item').forEach(item => item.classList.toggle('active', item.dataset.table === table));
        renderDatabaseRows(result);
    }

    function renderDatabaseRows(result) {
        $('#database-current-title').textContent = `${result.table_label}（${result.table}）`;
        $('#database-current-desc').textContent = `当前第 ${fmt(result.pagination.page)} 页 · 共 ${fmt(result.pagination.pages)} 页`;
        if ($('#database-preview-note')) $('#database-preview-note').hidden = !result.preview_truncated;
        $('#database-field-help').innerHTML = (result.columns || []).map(column => `<span class="badge rounded-pill ${column.editable ? 'badge-soft-primary' : 'badge-soft-muted'}" title="${escapeAttr(column.type || '')}">${escapeHtml(column.label)} · ${escapeHtml(column.name)}</span>`).join('');
        $('#database-table-head').innerHTML = `<tr>${result.columns.map(column => `<th title="${escapeAttr(column.name)}">${escapeHtml(column.label)}</th>`).join('')}<th class="text-end">操作</th></tr>`;
        $('#database-table-body').innerHTML = result.rows.length ? result.rows.map(row => `<tr>${result.columns.map(column => `<td class="database-cell">${formatDatabaseCell(row[column.name])}</td>`).join('')}<td class="text-end text-nowrap"><button class="btn btn-sm btn-outline-primary" data-action="database-edit-row" data-row-id="${row.id}">编辑</button><button class="btn btn-sm btn-outline-danger ms-1" data-action="database-delete-row" data-row-id="${row.id}">删除</button></td></tr>`).join('') : `<tr><td colspan="${result.columns.length + 1}" class="text-center text-muted py-5">没有符合条件的记录</td></tr>`;
        $('#database-pagination-info').textContent = `第 ${fmt(result.pagination.page)} / ${fmt(result.pagination.pages)} 页，共 ${fmt(result.pagination.total)} 条`;
    }

    function formatDatabaseCell(value) {
        if (value === null || value === undefined || value === '') return '<span class="text-muted">NULL</span>';
        const text = String(value);
        const short = text.length > 100 ? `${text.slice(0, 100)}…` : text;
        return `<span title="${escapeAttr(text.slice(0, 500))}">${escapeHtml(short)}</span>`;
    }

    async function openDatabaseEdit(rowId) {
        const rowIdNum = Number(rowId);
        // 从详情接口拉取完整字段（列表接口对 raw_data / 头像做了预览截断，防止截断值覆盖原数据）
        const res = await api(`/api/database/${encodeURIComponent(state.database.table)}/rows/${rowIdNum}`);
        const row = res.row || {};
        const form = $('#database-edit-form');
        form.dataset.rowId = rowId;
        $('#database-edit-subtitle').textContent = `${state.database.table} 表 · ID ${rowId}（已加载完整字段内容）`;
        form.innerHTML = state.database.columns.map(column => {
            const value = row[column.name] ?? '';
            const readonly = column.editable ? '' : 'readonly';
            const longField = ['raw_data', 'message'].includes(column.name) || String(value).length > 120;
            const control = longField
                ? `<textarea class="form-control" rows="4" data-db-field="${escapeAttr(column.name)}" ${readonly}>${escapeHtml(value)}</textarea>`
                : `<input class="form-control" data-db-field="${escapeAttr(column.name)}" value="${escapeAttr(value)}" ${readonly}>`;
            return `<div class="mb-3"><label class="form-label">${escapeHtml(column.label)} <code>${escapeHtml(column.name)}</code> ${column.editable ? '' : '<span class="badge badge-soft-muted">只读</span>'}</label>${control}<div class="form-text">类型：${escapeHtml(column.type || '未指定')}</div></div>`;
        }).join('');
        bootstrap.Modal.getOrCreateInstance($('#database-edit-modal')).show();
    }

    async function saveDatabaseRow() {
        const form = $('#database-edit-form');
        const rowId = form.dataset.rowId;
        const changes = {};
        state.database.columns.filter(column => column.editable).forEach(column => {
            const input = form.querySelector(`[data-db-field="${CSS.escape(column.name)}"]`);
            if (input) changes[column.name] = input.value;
        });
        await api(`/api/database/${encodeURIComponent(state.database.table)}/rows/${encodeURIComponent(rowId)}`, {
            method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ changes })
        });
        bootstrap.Modal.getOrCreateInstance($('#database-edit-modal')).hide();
        toast('数据库记录已保存');
        await loadDatabaseRows(state.database.table, state.database.page);
    }

    async function deleteDatabaseRow(rowId) {
        if (!confirm(`确定删除 ${state.database.table} 表中 ID=${rowId} 的记录？此操作不可恢复。`)) return;
        await api(`/api/database/${encodeURIComponent(state.database.table)}/rows/${encodeURIComponent(rowId)}`, { method: 'DELETE' });
        toast('记录已删除');
        await loadDatabaseRows(state.database.table, state.database.page);
    }

    // ------------------------------------------------------------ 事件绑定与初始化
    async function refreshCurrent(options = {}) {
        if (state.page === 'dashboard') return loadDashboard();
        if (state.page === 'import') {
            const jobs = [loadIntegrationStatus(), loadMoectStatus(), loadQCEStatus(), loadImportHistory()];
            return Promise.all(jobs).then(() => { loadMoectConversations(true).catch(() => {}); });
        }
        if (state.page === 'analytics') return loadAnalytics();
        if (state.page === 'annual') return loadAnnual();
        if (state.page === 'export') return loadExportCandidates();
        if (state.page === 'database') return state.database.table ? loadDatabaseRows(state.database.table, state.database.page) : loadDatabaseTables();
        if (state.page === 'config') return Promise.all([loadUsers(true), loadAIConfig(), loadIntegrationStatus()]);
    }

    function bindEvents() {
        if (state.eventsBound) return;
        state.eventsBound = true;

        // 桌面侧栏折叠记忆
        try {
            if (localStorage.getItem('chatAnalyzer.sidebarCollapsed') === '1') document.body.classList.add('sidebar-collapsed');
        } catch (e) {}
        const icon = $('#theme-toggle i');
        if (icon) icon.className = isDark() ? 'bi bi-sun' : 'bi bi-moon-stars';

        document.addEventListener('click', async (event) => {
            const el = event.target.closest('[data-action]');
            if (!el) return;
            const tag = (el.tagName || '').toUpperCase();
            // select / input 上的刷新动作统一由 change 事件处理，避免点选下拉瞬间触发错误参数
            if ((tag === 'SELECT' || tag === 'INPUT') && ['reload-export-candidates', 'toggle-user-filter'].includes(el.dataset.action)) return;

            const action = el.dataset.action;
            try {
                switch (action) {
                    case 'toggle-sidebar': sidebarOpenOnMobile(true); break;
                    case 'close-sidebar': sidebarOpenOnMobile(false); break;
                    case 'toggle-sidebar-collapse': {
                        const collapsed = document.body.classList.toggle('sidebar-collapsed');
                        try { localStorage.setItem('chatAnalyzer.sidebarCollapsed', collapsed ? '1' : '0'); } catch (e) {}
                        setTimeout(() => Object.values(charts).forEach(c => { try { c.resize(); } catch (e) {} }), 230);
                        break;
                    }
                    case 'toggle-theme': setTheme(isDark() ? 'light' : 'dark'); break;
                    case 'reload-dashboard': await loadDashboard(); break;
                    case 'refresh-current': await refreshCurrent(); break;
                    case 'reload-database': await loadDatabaseRows(); break;
                    case 'database-search': await loadDatabaseRows(state.database.table, 1); break;
                    case 'database-select-table': await loadDatabaseRows(el.dataset.table, 1); break;
                    case 'database-prev-page': await loadDatabaseRows(state.database.table, Math.max(1, state.database.page - 1)); break;
                    case 'database-next-page': await loadDatabaseRows(state.database.table, Math.min(state.database.pages || 1, state.database.page + 1)); break;
                    case 'database-edit-row': await openDatabaseEdit(el.dataset.rowId); break;
                    case 'database-save-row': await saveDatabaseRow(); break;
                    case 'database-delete-row': await deleteDatabaseRow(el.dataset.rowId); break;
                    case 'reload-users': await loadUsers(true); break;
                    case 'toggle-user-filter': renderUsers(); break;
                    case 'save-user': await saveUser(el.dataset.userId); break;
                    case 'parse-qq-remark': await parseQQRemark(); break;
                    case 'save-paths': await savePaths(); break;
                    case 'integration-guide-toggle': toggleIntegrationGuide(el); break;
                    case 'integration-detect': await runIntegrationDetect(el.dataset.platform || null); break;
                    case 'integration-test': await runIntegrationTest(el.dataset.platform); break;
                    case 'integration-prompt': await runIntegrationPrompt(el.dataset.platform || null); break;
                    case 'save-ai-config': await saveAIConfig(); break;
                    case 'cleanup-db': await cleanupDb(); break;
                    case 'import': await importData(el.dataset.platform); break;
                    case 'reload-import-history': await loadImportHistory(); break;
                    case 'moect-refresh-status': await loadMoectStatus(); break;
                    case 'moect-reload-conversations': await loadMoectConversations(false); break;
                    case 'moect-sync-all': await syncMoect(null); break;
                    case 'moect-sync-full': {
                        if (!window.confirm('全量同步会重新读取 Moect 快照中的全部历史消息（已存在的自动跳过，不会重复写入），用于补全之前未完整同步的会话。继续？')) break;
                        await syncMoect(null, false);
                        break;
                    }
                    case 'moect-sync-selected': {
                        const ids = Array.from(state.moectSelected);
                        if (!ids.length) { toast('请先勾选要同步的会话', 'warning'); break; }
                        await syncMoect(ids);
                        break;
                    }
                    case 'moect-refresh-snapshot': await refreshMoectSnapshot(); break;
                    case 'moect-import-export': {
                        const input = $('#import-wechat-path');
                        if (input) input.value = el.dataset.path || '';
                        await importData('wechat');
                        break;
                    }
                    case 'qce-refresh-status': await loadQCEStatus(); break;
                    case 'qce-launch': await launchQCE(); break;
                    case 'qce-load-sessions': await loadQCESessions(true, false); break;
                    case 'qce-sync-all': await syncQCE({ scope: 'all' }); break;
                    case 'qce-sync-friends': await syncQCE({ scope: 'friends' }); break;
                    case 'qce-sync-groups': await syncQCE({ scope: 'groups' }); break;
                    case 'qce-sync-selected': {
                        const keys = Array.from(state.qceSelected);
                        if (!keys.length) { toast('请先点击“加载好友与群聊”并勾选会话', 'warning'); break; }
                        await syncQCE({ scope: 'selected', session_keys: keys });
                        break;
                    }
                    case 'reload-export-candidates': await loadExportCandidates(); break;
                    case 'select-all-export-groups': {
                        saveSelectedExportGroups();
                        const remembered = new Set(loadSelectedExportGroupKeys());
                        filteredExportGroupsVisibleSetAll(remembered, true);
                        break;
                    }
                    case 'clear-export-groups': {
                        saveSelectedExportGroups();
                        filteredExportGroupsVisibleSetAll(new Set(), false);
                        break;
                    }
                    case 'export-json': await exportJson(); break;
                    case 'export-person': await exportJson(el.dataset.personKey); break;
                    case 'reload-analytics': await loadAnalytics(); break;
                    case 'reload-keywords': await loadKeywords(); break;
                    default: break;
                }
            } catch (error) {
                toast(error.message, 'error');
            }
        });

        document.addEventListener('input', (event) => {
            const input = event.target.closest('[data-user-name]');
            if (input) scheduleUserAutoSave(input);
            const groupInput = event.target.closest('[data-export-group-key]');
            if (groupInput) saveSelectedExportGroups();
            if (event.target.id === 'user-search') renderUsers();
            if (event.target.id === 'moect-search') renderMoectConversations();
            if (event.target.id === 'qce-session-search') renderQCESessions();
            if (event.target.id === 'export-cand-search') renderExportCandidates();
            if (event.target.id === 'export-group-search') { saveSelectedExportGroups(); renderExportGroups(); }
        });

        document.addEventListener('change', async (event) => {
            const target = event.target;
            if (target.matches('[data-moect-session]')) {
                if (target.checked) state.moectSelected.add(target.dataset.moectSession);
                else state.moectSelected.delete(target.dataset.moectSession);
                updateMoectSelectedLabel();
            }
            if (target.id === 'moect-select-all') {
                $$('#moect-conversation-table [data-moect-session]').forEach((cb) => {
                    cb.checked = target.checked;
                    if (target.checked) state.moectSelected.add(cb.dataset.moectSession);
                    else state.moectSelected.delete(cb.dataset.moectSession);
                });
                updateMoectSelectedLabel();
            }
            if (target.matches('[data-qce-session]')) {
                if (target.checked) state.qceSelected.add(target.dataset.qceSession);
                else state.qceSelected.delete(target.dataset.qceSession);
            }
            if (target.id === 'qce-select-all') {
                const visibleKeys = new Set(filteredQCESessions().map(s => s.key));
                $$('#qce-session-table [data-qce-session]').forEach((cb) => { cb.checked = target.checked; });
                visibleKeys.forEach((k) => { if (target.checked) state.qceSelected.add(k); else state.qceSelected.delete(k); });
                renderQCESessions();
            }
            if (target.id === 'qce-kind-filter') renderQCESessions();
            if (target.id === 'year-selector') loadAnnual().catch(e => toast(e.message, 'error'));
            if (target.id === 'export-min-messages' || target.id === 'export-mode' || target.id === 'export-platform') {
                try { await loadExportCandidates(); } catch (e) { toast(e.message, 'error'); }
            }
            if (target.id === 'filter-min-messages' || target.id === 'show-group-users') renderUsers();
            if (target.id === 'database-limit') loadDatabaseRows(state.database.table, 1).catch(e => toast(e.message, 'error'));
            if (target.id === 'export-remote-ai') {
                const fields = $('#remote-ai-fields');
                if (fields) fields.hidden = !target.checked;
            }
        });

        document.addEventListener('keydown', (event) => {
            if (event.key === 'Enter' && event.target.id === 'database-search') {
                event.preventDefault();
                loadDatabaseRows(state.database.table, 1).catch(e => toast(e.message, 'error'));
            }
            if (event.key === 'Enter' && event.target.id === 'qq-remark-input') {
                event.preventDefault();
                parseQQRemark().catch(e => toast(e.message, 'error'));
            }
        });

        document.addEventListener('blur', (event) => {
            const input = event.target.closest('[data-user-name]');
            if (input) {
                const id = input.dataset.userName;
                clearTimeout(state.userAutoSaveTimers[id]);
                if (input.value.trim() !== (input.dataset.originalName || '') && input.value.trim()) {
                    saveUser(id, { silent: true }).catch(error => toast(error.message, 'error'));
                }
            }
        }, true);

        // 移动端点击遮罩或导航项后自动收起抽屉
        $('#sidebar-backdrop')?.addEventListener('click', () => sidebarOpenOnMobile(false));
        $$('#app-sidebar .nav-item').forEach(a => a.addEventListener('click', () => { if (window.innerWidth < 992) sidebarOpenOnMobile(false); }));
        $('#database-search')?.addEventListener('search', () => loadDatabaseRows(state.database.table, 1));

        // 恢复导出页本地记忆
        try {
            const savedToken = localStorage.getItem('chatAnalyzer.remoteToken');
            if (savedToken && $('#export-remote-token')) $('#export-remote-token').value = savedToken;
        } catch (e) {}

        // 报告类型切换交由 report_center.js 处理；此处兜底
        $('#reportType')?.addEventListener('change', (event) => {
            const box = $('#duoUserSelection');
            if (box) box.hidden = event.target.value !== 'duo';
        });
    }

    function filteredExportGroupsVisibleSetAll(targetSet, checked) {
        const q = ($('#export-group-search')?.value || '').trim().toLowerCase();
        const groups = state.exportGroups.filter(g => !q || `${g.display_name || ''} ${g.chat_name || ''}`.includes(q));
        groups.forEach((g) => { if (checked) targetSet.add(g.group_key); else targetSet.delete(g.group_key); });
        try { localStorage.setItem('chatAnalyzer.selectedExportGroupKeys', JSON.stringify(Array.from(targetSet))); } catch (e) {}
        renderExportGroups();
    }

    window.ChatAnalyzerApp = {
        init(page) {
            state.page = page || 'dashboard';
            bindEvents();
            refreshCurrent().catch(error => toast(error.message, 'error'));
        },
        toast, api
    };

    if (document.body.dataset.page !== 'report-view') {
        window.ChatAnalyzerApp.init(window.APP_PAGE || document.body.dataset.page || 'dashboard');
    }
})();
