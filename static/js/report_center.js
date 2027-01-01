/*
 * 报告中心与报告查看页逻辑。
 * 报告中心负责生成和历史列表；报告查看页负责结构化渲染完整报告。
 */
(function () {
    const $ = (selector) => document.querySelector(selector);
    let currentTaskId = null;
    let pollingTimer = null;
    let renderedCharts = [];

    function toast(message, type = 'success') {
        if (window.ChatAnalyzerApp) window.ChatAnalyzerApp.toast(message, type);
        else alert(message);
    }

    async function api(url, options = {}) {
        if (window.ChatAnalyzerApp) return window.ChatAnalyzerApp.api(url, options);
        const response = await fetch(url, options);
        const contentType = response.headers.get('content-type') || '';
        const data = contentType.includes('application/json') ? await response.json() : await response.text();
        if (!response.ok) throw new Error(data.error || data.message || '请求失败');
        return data;
    }

    function localDateStr(d) {
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, '0');
        const day = String(d.getDate()).padStart(2, '0');
        return `${y}-${m}-${day}`;
    }

    async function setDefaultDates() {
        if (!$('#startDate') || !$('#endDate')) return;
        let end = new Date();
        try {
            const stats = await api('/api/stats/basic');
            if (stats.last_date) end = new Date(stats.last_date + 'T12:00:00');
        } catch (_) { /* No data yet, use this year. */ }
        const start = new Date(end.getFullYear(), 0, 1);
        if ($('#startDate') && !$('#startDate').value) $('#startDate').value = localDateStr(start);
        if ($('#endDate') && !$('#endDate').value) $('#endDate').value = localDateStr(end);
    }

    let duoCandidatesLoaded = false;

    async function loadDuoCandidates(force = false) {
        const select = $('#duoContactSelect');
        if (!select) return;
        if (duoCandidatesLoaded && !force) return;
        const previous = select.value;
        select.disabled = true;
        select.innerHTML = '<option value="">正在加载联系人...</option>';
        try {
            const result = await api('/api/duo/candidates');
            const candidates = result.candidates || result || [];
            select.innerHTML = '<option value="">选择联系人...</option>';
            candidates.forEach(candidate => {
                const platformLabel = candidate.platform === 'wechat' ? '微信' : candidate.platform === 'qq' ? 'QQ' : (candidate.platform || '未知');
                const name = candidate.real_name || candidate.nickname || candidate.name || candidate.identifier || '未命名';
                const count = candidate.message_count != null ? ` · ${Number(candidate.message_count).toLocaleString('zh-CN')} 条` : '';
                const value = candidate.user_id ?? candidate.id;
                select.add(new Option(`${name}（${platformLabel}${count}）`, value));
            });
            if (previous && Array.from(select.options).some(option => option.value === previous)) select.value = previous;
            duoCandidatesLoaded = true;
        } catch (error) {
            select.innerHTML = '<option value="">加载失败，请重试</option>';
            throw error;
        } finally {
            select.disabled = false;
        }
    }

    let groupCandidatesCache = [];
    let groupCandidatesLoaded = false;
    const groupSelectedIds = new Set();

    function getSelectedGroups() {
        return Array.from(groupSelectedIds)
            .map(uid => groupCandidatesCache.find(c => String(c.user_id) === String(uid)))
            .filter(Boolean);
    }

    function renderGroupSelectedChips() {
        const box = $('#groupSelectedChips');
        const countEl = $('#groupSelectCount');
        const chosen = getSelectedGroups();
        if (countEl) {
            countEl.textContent = chosen.length
                ? (chosen.length === 1 ? '已选 1 个群（单群年报）' : `已选 ${chosen.length} 个群（将合并统计）`)
                : '已选 0 个群';
        }
        if (!box) return;
        const platforms = new Set(chosen.map(c => c.platform || 'wechat'));
        const mixed = platforms.size > 1;
        box.innerHTML = chosen.map(c => `
            <span class="group-pick-chip ${chosen.length > 1 ? (mixed ? 'is-warn' : 'is-merge') : ''}" title="${escapeAttr(c.name)}">
                <span>${escapeHtml(c.name)}<span style="opacity:.65"> · ${fmt(c.message_count)} 条</span></span>
                <button type="button" class="chip-x" data-group-chip-remove="${escapeAttr(c.user_id)}" aria-label="移除 ${escapeAttr(c.name)}">×</button>
            </span>
        `).join('');
    }

    function updateGroupHint() {
        const hint = $('#groupSelectHint');
        if (!hint) return;
        const chosen = getSelectedGroups();
        hint.classList.remove('is-warn');
        if (!chosen.length) {
            hint.textContent = '点击群名即可选择多个群：选 1 个生成本群年报；选 2 个及以上会合并当作一个虚拟群统计（同一微信/QQ 好友跨群按同一人合并，仅支持同平台群聊）。成员优先显示「群昵称」，支持导出卡片套图与长图。';
        } else if (chosen.length === 1) {
            const c = chosen[0];
            const sizeNote = c.size_estimated
                ? `人数按发言人数估算（约 ${c.member_count} 人）`
                : `当前群成员快照 ${c.member_count} 人`;
            hint.textContent = `已选「${c.name}」：${sizeNote}；报告仅统计上方日期范围内该群消息，名字优先用群昵称。`;
        } else {
            const platforms = new Set(chosen.map(c => c.platform || 'wechat'));
            if (platforms.size > 1) {
                hint.classList.add('is-warn');
                hint.textContent = `已选 ${chosen.length} 个群，但包含微信与 QQ 两个平台：暂不支持跨平台合并，请只保留同一平台的群聊。`;
            } else {
                const total = chosen.reduce((s, c) => s + (Number(c.message_count) || 0), 0);
                const names = chosen.map(c => c.name).join('、');
                hint.textContent = `将把 ${chosen.length} 个群（${names}）合并当作一个虚拟群统计，累计约 ${fmt(total)} 条：同一微信/QQ 好友跨群按同一人合并，各群并列统计、不分主副群；日期范围与统计口径同单群报告。`;
            }
        }
    }

    function syncGroupSelectUI() {
        const select = $('#groupSelect');
        if (select) {
            Array.from(select.options).forEach(opt => {
                opt.selected = Boolean(opt.value) && groupSelectedIds.has(String(opt.value));
            });
        }
        renderGroupSelectedChips();
        updateGroupHint();
    }

    function renderGroupOptions() {
        const select = $('#groupSelect');
        if (!select) return;
        const keyword = ($('#groupSearchInput')?.value || '').trim().toLowerCase();
        const filtered = groupCandidatesCache.filter(c => {
            if (!keyword) return true;
            return `${c.name || ''} ${c.identifier || ''}`.toLowerCase().includes(keyword);
        });
        select.innerHTML = '';
        if (!filtered.length) {
            select.add(new Option(keyword ? '没有匹配的群聊' : '暂无群聊数据', ''));
            syncGroupSelectUI();
            return;
        }
        filtered.forEach(c => {
            const platformLabel = c.platform === 'wechat' ? '微信' : c.platform === 'qq' ? 'QQ' : (c.platform || '');
            const memberText = c.member_count ? `${c.size_estimated ? '约' : ''}${c.member_count}人` : '';
            const label = `${c.name} ｜ ${platformLabel} · ${memberText} · ${fmt(c.message_count)} 条`;
            const opt = new Option(label, String(c.user_id));
            opt.selected = groupSelectedIds.has(String(c.user_id));
            select.add(opt);
        });
        syncGroupSelectUI();
    }

    async function loadGroupCandidates(force = false) {
        const select = $('#groupSelect');
        if (!select) return;
        if (groupCandidatesLoaded && !force) return;
        select.innerHTML = '<option value="">正在加载群列表...</option>';
        try {
            const result = await api('/api/group/candidates');
            groupCandidatesCache = result.candidates || [];
            groupCandidatesLoaded = true;
            // 清理已不存在的已选 ID
            const validIds = new Set(groupCandidatesCache.map(c => String(c.user_id)));
            Array.from(groupSelectedIds).forEach(uid => { if (!validIds.has(uid)) groupSelectedIds.delete(uid); });
            if (!groupSelectedIds.size && groupCandidatesCache.length) {
                groupSelectedIds.add(String(groupCandidatesCache[0].user_id));
            }
            renderGroupOptions();
        } catch (error) {
            select.innerHTML = '<option value="">群列表加载失败，点上方「刷新」重试</option>';
            throw error;
        }
    }

    function syncReportTypeUI(typeValue) {
        const value = typeValue || $('#reportType')?.value || 'personal';
        const duo = value === 'duo';
        const group = value === 'group';
        if ($('#duoUserSelection')) $('#duoUserSelection').hidden = !duo;
        if ($('#groupUserSelection')) $('#groupUserSelection').hidden = !group;
        if ($('#aiSwitchWrap')) $('#aiSwitchWrap').hidden = group;
        if ($('#rankingWrap')) $('#rankingWrap').hidden = value === 'duo';
        if ($('#rankingLimit')) {
            const input = $('#rankingLimit');
            input.max = group ? '50' : '100';
            if (group && Number(input.value) > 50) input.value = '50';
        }
        if (group && $('#enableAI')) $('#enableAI').checked = false;
        if (duo) loadDuoCandidates().catch(error => toast(error.message, 'error'));
        if (group) loadGroupCandidates().catch(error => toast(error.message, 'error'));
    }

    function getParams() {
        const type = $('#reportType')?.value || 'personal';
        const params = {
            type,
            start_date: $('#startDate')?.value,
            end_date: $('#endDate')?.value,
            ranking_limit: parseInt($('#rankingLimit')?.value || '20', 10),
            enable_ai: Boolean($('#enableAI')?.checked)
        };
        if (type === 'duo') {
            params.contact_id = $('#duoContactSelect')?.value;
            params.use_ai = params.enable_ai;
        }
        if (type === 'group') {
            const ids = Array.from(groupSelectedIds);
            params.group_user_ids = ids;
            params.group_user_id = ids[0] || '';
            params.enable_ai = false;
        }
        return params;
    }

    function validateParams(params) {
        if (!params.start_date || !params.end_date) {
            toast('请选择报告时间范围', 'warning');
            return false;
        }
        if (params.start_date > params.end_date) {
            toast('开始日期不能晚于结束日期', 'warning');
            return false;
        }
        if (params.type === 'duo' && !params.contact_id) {
            toast('请选择要对比的聊天对象', 'warning');
            return false;
        }
        if (params.type === 'group') {
            const ids = params.group_user_ids || [];
            if (!ids.length) {
                toast('请选择至少一个群聊生成年报', 'warning');
                return false;
            }
            if (ids.length > 20) {
                toast('一次最多合并 20 个群聊，请减少所选群数量', 'warning');
                return false;
            }
            const chosen = ids.map(uid => groupCandidatesCache.find(c => String(c.user_id) === String(uid))).filter(Boolean);
            const platforms = new Set(chosen.map(c => c.platform || 'wechat'));
            if (platforms.size > 1) {
                toast('暂不支持微信与 QQ 群跨平台合并，请只选择同一平台的群聊', 'warning');
                return false;
            }
            if (params.start_date > params.end_date) {
                toast('开始日期不能晚于结束日期', 'warning');
                return false;
            }
        }
        return true;
    }

    async function generateReport() {
        const params = getParams();
        if (!validateParams(params)) return;
        const button = $('#generateReportBtn');
        const progressCard = $('#progressCard');
        const progressBar = $('#reportProgressBar');
        const progressText = $('#progressText');
        if (button) button.disabled = true;
        if (progressCard) progressCard.hidden = false;
        if (progressBar) progressBar.style.width = '0%';
        if (progressText) progressText.textContent = '正在创建任务...';
        // 同步预开新标签页，避免异步生成完成后 window.open 被浏览器拦截
        const reportWin = window.open('about:blank', '_blank');
        if (reportWin) {
            try {
                reportWin.document.write('<html><head><meta charset="utf-8"><title>报告生成中…</title></head><body style="font-family:system-ui,-apple-system,sans-serif;padding:48px;color:#475569;"><h3>正在生成报告…</h3><p>数据计算完成后此页会自动跳转到报告结果，请勿关闭。</p></body></html>');
                reportWin.document.close();
            } catch (e) {}
        }
        try {
            if (params.type === 'group') {
                const chosenGroups = (params.group_user_ids || [])
                    .map(uid => groupCandidatesCache.find(c => String(c.user_id) === String(uid)))
                    .filter(Boolean);
                const isMerged = chosenGroups.length > 1;
                // 异步任务 + 真实阶段进度：进度条与文案完全来自后端 ProgressTracker，不再用假定时器推进
                const result = await api('/api/group/report', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ...params, async: true })
                });
                if (result.task_id) {
                    pollReportTask(result.task_id, reportWin);
                    return;
                }
                if (result.report_id) {
                    if (progressBar) progressBar.style.width = '100%';
                    if (progressText) progressText.textContent = isMerged ? '群聊合并年度报告生成完成，已在新标签页打开' : '群聊年度报告生成完成，已在新标签页打开';
                    navigateReportWindow(reportWin, `/report-view/${encodeURIComponent(result.report_id)}`);
                    loadHistoryReports().catch(() => {});
                    if (button) button.disabled = false;
                    return;
                }
                throw new Error('群报告生成接口未返回任务编号');
            }
            if (params.type === 'duo') {
                const result = await api('/api/duo/report', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ...params, async: true })
                });
                if (result.task_id) {
                    pollReportTask(result.task_id, reportWin);
                    return;
                }
                if (result.report_id) {
                    navigateReportWindow(reportWin, `/report-view/${encodeURIComponent(result.report_id)}`);
                    loadHistoryReports().catch(() => {});
                } else {
                    try { sessionStorage.setItem('duo_inline_report', JSON.stringify(result.report || result)); } catch (e) {}
                    navigateReportWindow(reportWin, '/report-view/inline');
                }
                if (progressBar) progressBar.style.width = '100%';
                if (progressText) progressText.textContent = '双人报告生成完成，已在新标签页打开';
                if (button) button.disabled = false;
                return;
            }
            const result = await api('/api/reports/generate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(params)
            });
            currentTaskId = result.task_id;
            pollReportTask(result.task_id, reportWin);
        } catch (error) {
            if (reportWin && !reportWin.closed) reportWin.close();
            toast(error.message, 'error');
            if (button) button.disabled = false;
        }
    }

    function navigateReportWindow(targetWindow, url) {
        if (targetWindow && !targetWindow.closed) {
            targetWindow.location.href = url;
        } else {
            window.open(url, '_blank');
        }
    }

    function setProgressUI(percent, message) {
        const p = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
        if ($('#reportProgressBar')) $('#reportProgressBar').style.width = `${p}%`;
        if ($('#progressText')) $('#progressText').textContent = `${message || '正在生成报告...'}（${p}%）`;
    }

    function pollReportTask(taskId, reportWin = null) {
        clearInterval(pollingTimer);
        if (!taskId) return;
        pollingTimer = setInterval(async () => {
            try {
                const progress = await api(`/api/reports/progress/${taskId}`);
                const percent = progress.progress ?? progress.percentage ?? 0;
                setProgressUI(percent, progress.message);
                if (progress.status === 'completed') {
                    clearInterval(pollingTimer);
                    if ($('#generateReportBtn')) $('#generateReportBtn').disabled = false;
                    const reportId = progress.report_id || progress.result;
                    if (reportId && typeof reportId === 'string') {
                        if ($('#reportProgressBar')) $('#reportProgressBar').style.width = '100%';
                        if ($('#progressText')) $('#progressText').innerHTML = `报告生成完成，<a href="/report-view/${encodeURIComponent(reportId)}" target="_blank">点击查看</a>`;
                        navigateReportWindow(reportWin, `/report-view/${encodeURIComponent(reportId)}`);
                        loadHistoryReports().catch(() => {});
                    } else {
                        try { sessionStorage.setItem('duo_inline_report', JSON.stringify(progress.report || progress)); } catch (e) {}
                        navigateReportWindow(reportWin, '/report-view/inline');
                    }
                } else if (progress.status === 'error' || progress.status === 'failed' || progress.status === 'cancelled') {
                    clearInterval(pollingTimer);
                    if (reportWin && !reportWin.closed) reportWin.close();
                    if ($('#generateReportBtn')) $('#generateReportBtn').disabled = false;
                    toast(progress.message || progress.error || '报告生成失败', 'error');
                } else if (progress.status === 'not_found') {
                    clearInterval(pollingTimer);
                    if (reportWin && !reportWin.closed) reportWin.close();
                    if ($('#generateReportBtn')) $('#generateReportBtn').disabled = false;
                    toast('生成任务不存在或已过期，请重试', 'error');
                }
            } catch (error) {
                clearInterval(pollingTimer);
                if (reportWin && !reportWin.closed) reportWin.close();
                if ($('#generateReportBtn')) $('#generateReportBtn').disabled = false;
                toast(error.message, 'error');
            }
        }, 400);
    }

    async function loadHistoryReports() {
        const container = $('#historyList');
        if (!container) return;
        const type = $('#historyTypeFilter')?.value || '';
        const reports = await api(`/api/reports/list?limit=50${type ? `&type=${encodeURIComponent(type)}` : ''}`);
        if (!reports.length) {
            container.innerHTML = '<div class="empty-state compact"><p>还没有报告。选择日期后点击「立即生成报告」。</p></div>';
            return;
        }
        container.innerHTML = reports.map(report => {
            const isDuoItem = report.report_type === 'duo';
            const isGroupItem = report.report_type === 'group';
            const isMergedGroup = isGroupItem && Boolean(report.is_merged);
            const badgeClass = isGroupItem ? (isMergedGroup ? 'text-bg-success' : 'text-bg-warning') : (isDuoItem ? 'text-bg-success' : 'text-bg-primary');
            const badgeText = isGroupItem ? (isMergedGroup ? `合并群年报${report.merged_count ? ' · ' + report.merged_count + '群' : ''}` : '群聊年报') : (isDuoItem ? '双人' : '个人');
            const subject = isGroupItem ? report.group_name : report.contact_name;
            const groupTitle = subject
                ? `<span class="text-truncate" style="max-width:300px" title="${escapeHtml(subject)}">「${escapeHtml(subject)}」</span>`
                : '';
            return `
            <div class="history-report-item">
                <div>
                    <div class="d-flex align-items-center gap-2 flex-wrap">
                        <span class="badge ${badgeClass}">${badgeText}</span>
                        ${groupTitle}
                        <strong>${escapeHtml(report.start_date || '全部')} ~ ${escapeHtml(report.end_date || '至今')}</strong>
                    </div>
                    <small class="text-muted">生成于 ${formatDate(report.generated_at)} · ${isGroupItem ? '支持长图与卡片导出' : (report.ai_enabled ? 'AI 已启用' : '未启用 AI')}</small>
                </div>
                <a class="btn btn-sm btn-primary" href="/report-view/${encodeURIComponent(report.id)}" target="_blank"><i class="bi bi-box-arrow-up-right me-1"></i>查看</a>
            </div>`;
        }).join('');
    }

    function whenChartReady(callback, retries = 80) {
        if (window.Chart) {
            callback();
            return;
        }
        if (retries <= 0) {
            const container = $('#reportViewContent');
            if (container) {
                container.insertAdjacentHTML('afterbegin', '<div class="alert alert-warning">图表库加载失败，已保留完整文本数据。</div>');
            }
            return;
        }
        setTimeout(() => whenChartReady(callback, retries - 1), 100);
    }

    async function loadReportView() {
        const container = $('#reportViewContent');
        if (!container) return;
        try {
            let report;
            const params = new URLSearchParams(window.location.search);
            if (window.REPORT_ID === 'inline' && params.get('payload')) {
                report = JSON.parse(decodeURIComponent(params.get('payload')));
            } else if (window.REPORT_ID === 'inline' && sessionStorage.getItem('duo_inline_report')) {
                report = JSON.parse(sessionStorage.getItem('duo_inline_report'));
            } else {
                report = await api(`/api/reports/${encodeURIComponent(window.REPORT_ID)}`);
            }
            renderReport(report, container);
        } catch (error) {
            container.classList.remove('empty-state');
            container.innerHTML = `<div class="alert alert-danger">报告加载失败：${escapeHtml(error.message)}</div>`;
        }
    }

    let friendAvatarMap = {};
    // 榜单展示人数：取报告生成时的 ranking_limit（排行榜展示人数），旧报告缺省按 20
    let reportRankLimit = 20;

    function resolveRankLimit(data) {
        const raw = Number(data?.parameters?.ranking_limit);
        if (Number.isFinite(raw) && raw > 0) return Math.min(100, Math.max(1, Math.round(raw)));
        return 20;
    }

    function scopeNote(text, extraClass = '') {
        if (!text) return '';
        return `<div class="scope-note ${extraClass}"><i class="bi bi-info-circle"></i><span>${escapeHtml(text)}</span></div>`;
    }

    function globalScopeBannerHtml(data, isDuo) {
        const isGroup = !isDuo && (data.report_type === 'group' || Boolean(data.group_info && data.member_rankings));
        if (isGroup) {
            const cn = data.caliber_notes || {};
            const gi = data.group_info || {};
            const isMergedGroup = Boolean(gi.is_merged);
            return `<div class="global-scope-banner">
                <div class="global-scope-title"><i class="bi bi-rulers"></i>${isMergedGroup ? '群聊合并年报 · 统计口径总说明' : '群聊年报 · 统计口径总说明'}</div>
                ${scopeNote(cn.scope || `仅统计「${gi.name || '所选群'}」在报告时间范围内的消息（包含大群，不套用个人年报 80 人小群过滤规则）。`, 'mb-1')}
                ${cn.merge ? scopeNote(cn.merge, 'mb-1') : ''}
                ${scopeNote(cn.names || '成员昵称优先级：当前群名片（群昵称） > 历史群内显示名 > 微信昵称 / QQ昵称。', 'mb-1')}
                ${scopeNote(cn.words || '字数仅统计文本/引用回复/转发类消息字符（含标点），图片、表情、系统消息计 0。', 'mb-1')}
                ${scopeNote(cn.night || '深夜为 23:00–06:00，早起为 06:00–09:00，连发为相邻间隔 ≤10 分钟。', 'mb-1')}
                ${isMergedGroup ? scopeNote(cn.silent || '潜水名单来自所选各群当前成员快照的并集与期内发言 wxid 差集（同一人跨群只算一次），仅供娱乐。', 'mb-1') : ''}
                ${scopeNote('报告和 PDF 会展示群昵称与头像。分享图片前请核对隐私选项、群名和词云。', 'mb-0')}
            </div>`;
        }
        if (isDuo) {
            return `<div class="global-scope-banner">
                <div class="global-scope-title"><i class="bi bi-rulers"></i>统计口径总说明</div>
                ${scopeNote('双人范围：仅统计你与选定好友的一对一私聊会话，双方发送的消息全部计入，不包含任何群聊记录。', 'mb-1')}
                ${scopeNote('指标细节：文本总长度仅统计文本(text)与引用回复(reply)消息的正文字符（含标点与字母数字）；平均回复间隔取相邻反向发言且间隔小于 24 小时的样本；词云为清洗链接/占位符并去停用词后的分词频率。', 'mb-0')}
            </div>`;
        }
        const ga = data.group_analysis || {};
        const th = Number(ga.threshold || 80);
        const exclText = ga.excluded_other_messages != null
            ? `已排除 >${th} 人大群他人消息 ${fmt(ga.excluded_other_messages)} 条`
            : `排除 >${th} 人大群他人消息`;
        return `<div class="global-scope-banner">
            <div class="global-scope-title"><i class="bi bi-rulers"></i>统计口径总说明</div>
            ${scopeNote(`主统计口径（核心概览、分布、日历、时间趋势、深度洞察、好友榜单）：私聊消息全部计入（双方收发都算）＋群里我发的全部计入（不限群人数）＋≤${th} 人小群他人发言计入；${exclText}。`, 'mb-1')}
            ${scopeNote('字数与句长口径：字数为「字符数」，包含标点、字母与数字，仅文本(text)/引用回复(reply)/转发(forward)类消息计字（图片、表情、语音、系统消息等计 0）；「句长」分母仅为文本+引用回复条数，而核心概览的「计入平均长度」分母含图片等非文本消息，两者略有差异属正常。', 'mb-1')}
            ${scopeNote(`特殊模块与去重说明：「水群观察室」单独统计全部群原始消息（含大群他人发言，不受上述 80 人过滤影响）；私聊好友按会话显示名去重（不含群）；微信群人数优先取本机微信快照成员数，缺失时或 QQ 群按群内发言去重人数估算（标「约」）。`, 'mb-0')}
        </div>`;
    }

    function renderReport(report, container) {
        const data = normalizeReport(report);
        window.__CURRENT_REPORT_DATA__ = data;
        reportRankLimit = resolveRankLimit(data);
        buildFriendAvatarMap(data);
        const isDuo = data.report_type === 'duo' || Boolean(data.participants);
        const isGroup = !isDuo && (data.report_type === 'group' || Boolean(data.group_info && data.member_rankings));
        container.classList.remove('empty-state');
        const bodyHtml = isGroup ? renderGroupReportBody(data) : (isDuo ? `
                ${renderDuoParticipants(data)}
                ${renderDuoAnalysis(data)}
                ${renderDuoDistributions(data)}
                ${renderAIAnalysis(data.ai_analysis)}
        ` : `
                ${renderBasicStats(data.basic_stats, data.group_analysis)}
                ${renderDistributions(data.basic_stats)}
                ${renderChatCalendar(data)}
                ${renderTimeAnalysis(data.time_analysis)}
                ${renderDeepStatistics(data.deep_statistics)}
                ${renderSocialAnalysis(data.social_analysis)}
                ${renderGroupWaterStats(data.group_analysis)}
                ${renderFullDataDetails(data)}
                ${renderAIAnalysis(data.ai_analysis)}
        `);
        container.innerHTML = `
            <div class="report-rendered">
                ${isGroup ? renderGroupHero(data) : renderReportHeader(data)}
                <details class="report-scope-info"><summary>查看统计范围与计算方式</summary>
                    ${globalScopeBannerHtml(data, isDuo)}
                </details>
                ${bodyHtml}
                <details class="raw-report mt-4">
                    <summary>查看原始报告 JSON</summary>
                    <pre class="bg-light rounded-4 p-3 mt-3">${escapeHtml(JSON.stringify(data, null, 2))}</pre>
                </details>
            </div>
        `;
        const topExportBtn = document.getElementById('exportImagesBtn');
        if (topExportBtn) topExportBtn.innerHTML = isGroup
            ? '<i class="bi bi-images me-1"></i>导出群年报图片 · 5 张长图'
            : '<i class="bi bi-image-fill me-1"></i>导出图片 · 九图 / 全集';
        const fab = document.getElementById('imgExportFab');
        if (fab && isGroup) fab.innerHTML = '<i class="bi bi-images"></i>导出群年报 · 5 张长图';
        whenChartReady(() => isGroup ? drawGroupReportCharts(data) : drawReportCharts(data, isDuo));
    }

    function buildFriendAvatarMap(data) {
        friendAvatarMap = {};
        const explicit = data && typeof data.friend_avatars === 'object' ? data.friend_avatars : {};
        Object.keys(explicit || {}).forEach(name => {
            const entry = explicit[name];
            if (!entry) return;
            friendAvatarMap[name] = typeof entry === 'string'
                ? { avatar: entry, user_id: null }
                : { avatar: entry.avatar || '', user_id: entry.user_id || null };
        });
        const rankings = data?.social_analysis?.rankings || [];
        rankings.forEach(item => {
            if (item && item.friend_name && (item.avatar || item.user_id)) {
                const prev = friendAvatarMap[item.friend_name] || {};
                friendAvatarMap[item.friend_name] = {
                    avatar: item.avatar || prev.avatar || '',
                    user_id: item.user_id || prev.user_id || null
                };
            }
        });
    }

    function avatarMetaFor(friendName, userId, existingUrl) {
        const mapped = friendAvatarMap[friendName] || {};
        const uid = userId || mapped.user_id || null;
        let avatar = existingUrl || mapped.avatar || '';
        if (!avatar && uid) avatar = `/api/users/${encodeURIComponent(uid)}/avatar`;
        return { user_id: uid, avatar };
    }

    function normalizeReport(report) {
        const data = report?.report_data || report?.data || report || {};
        if (typeof data === 'string') {
            try { return JSON.parse(data); } catch { return { raw: data }; }
        }
        return data;
    }

    function renderReportHeader(data) {
        const period = data.period || {};
        const stats = data.basic_stats || {};
        const time = data.time_analysis || {};
        const deep = data.deep_statistics || {};
        const u1 = data.participants?.user1;
        const u2 = data.participants?.user2;
        const isDuo = Boolean(u1 && u2) || data.report_type === 'duo';
        const duoAvatars = (u1 && u2) ? `
                    <div class="duo-hero-avatars">
                        ${renderAvatar(u1.avatar_url, u1.name || u1.real_name || u1.nickname, u1.id, 'hero')}
                        ${renderAvatar(u2.avatar_url, u2.name || u2.real_name || u2.nickname, u2.id, 'hero')}
                        <div class="duo-hero-names">
                            <strong>${escapeHtml(u1.name || u1.real_name || u1.nickname || '')}</strong> × <strong>${escapeHtml(u2.name || u2.real_name || u2.nickname || '')}</strong>
                        </div>
                    </div>` : '';
        let peakHourText = `${time.summary?.busiest_hour?.hour ?? '-'} 时`;
        let peakCountText = `${fmt(time.summary?.busiest_hour?.count || 0)} 条`;
        if (isDuo && Array.isArray(data.time_distribution?.hourly_distribution)) {
            const hrs = data.time_distribution.hourly_distribution;
            const maxVal = Math.max(...hrs.map(v => Number(v) || 0), 0);
            const maxIdx = hrs.findIndex(v => (Number(v) || 0) === maxVal);
            peakHourText = `${maxIdx >= 0 ? maxIdx : '-'} 时`;
            peakCountText = `${fmt(maxVal)} 条`;
        }
        const tags = isDuo ? `
                        <span>消息 ${fmt(stats.total_messages)}</span>
                        <span>活跃 ${fmt(period.total_days || 0)} 天</span>
                        <span>${u1 ? escapeHtml(u1.name || u1.real_name || '') : '用户1'} ${fmt(stats.user1_stats?.message_count || 0)} 条</span>
                        <span>${u2 ? escapeHtml(u2.name || u2.real_name || '') : '用户2'} ${fmt(stats.user2_stats?.message_count || 0)} 条</span>
                    ` : `
                        <span>计入消息 ${fmt(stats.total_messages)}</span>
                        <span>私聊好友 ${fmt(stats.private_friends_count ?? stats.friends_count)} 人</span>
                        <span>活跃群聊 ${fmt(stats.group_sessions_count || data.group_analysis?.total_groups || 0)} 个</span>
                        <span>活跃 ${fmt(stats.active_days)} 天</span>
                        <span>连续活跃 ${fmt(deep.activity?.longest_active_streak_days || 0)} 天</span>
                    `;
        return `
            <div class="report-hero report-hero-pro">
                <div class="report-hero-main">
                    <div class="report-kicker">${isDuo ? 'Duo Insight' : 'Personal Insight'}</div>
                    <h3>${isDuo ? '双人聊天报告' : '个人聊天报告'}</h3>
                    ${duoAvatars}
                    <p>${escapeHtml(period.start_date || data.start_date || '全部')} 至 ${escapeHtml(period.end_date || data.end_date || '至今')}</p>
                    <div class="report-hero-tags">${tags}</div>
                    <div class="mt-3"><button type="button" class="btn btn-sm btn-primary rounded-pill px-3" data-open-export="1"><i class="bi bi-image-fill me-1"></i>导出图片</button></div>
                </div>
                <div class="report-hero-side">
                    <div class="report-meta">生成时间<br><strong>${formatDate(data.generated_at)}</strong></div>
                    <div class="report-hero-highlight">高峰 ${peakHourText}<br><strong>${peakCountText}</strong></div>
                </div>
            </div>
        `;
    }

    function renderDuoParticipants(data) {
        const u1 = data.participants?.user1 || {};
        const u2 = data.participants?.user2 || {};
        const stats = data.basic_stats || {};
        const card = (u, us) => `
            <div class="duo-participant-card">
                ${renderAvatar(u.avatar_url, u.name || u.real_name || u.nickname, u.id, 'lg')}
                <div style="min-width:0;flex:1;">
                    <h5>${escapeHtml(u.name || u.real_name || u.nickname || '未知用户')}</h5>
                    <p>${u.real_name && u.nickname && u.real_name !== u.nickname ? `昵称：${escapeHtml(u.nickname)} · ` : ''}账号：${escapeHtml(u.identifier || '')}</p>
                    <div class="d-flex align-items-center gap-2 mb-2">${platformBadges(u.platform)}</div>
                    <div class="duo-participant-metrics">
                        <span>消息 <b>${fmt(us.message_count)}</b> 条</span>
                        <span>字数 <b>${fmt(us.character_count)}</b></span>
                        <span>均长 <b>${us.avg_message_length || 0}</b> 字</span>
                    </div>
                </div>
            </div>
        `;
        return `
            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">👥</span><div><h4>对话双方</h4><p>两位参与者的头像、账号与发言概览</p>${scopeNote('仅统计双方一对一私聊会话中的消息条数与占比，不含群消息；各自发言占比分母为双方合计消息数。', 'mt-1 mb-0')}</div></div>
                <div class="duo-participant-grid">
                    ${card(u1, stats.user1_stats || {})}
                    ${card(u2, stats.user2_stats || {})}
                </div>
            </section>
        `;
    }

    function renderDuoAnalysis(data) {
        const interaction = data.interaction_analysis || {};
        const kw = data.keywords_analysis || {};
        const words = Array.isArray(kw.shared_keywords) ? kw.shared_keywords : [];
        const replyMin = interaction.average_reply_time_minutes || 0;
        const peak = interaction.peak_activity_hours || {};
        return `
            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">🤝</span><div><h4>互动分析</h4><p>平均回复间隔、双方活跃高峰与共同高频词</p>${scopeNote('仅双方一对一私聊；回复间隔为双向合并的平均值，词云与文本长度仅基于文本与引用回复消息。', 'mt-1 mb-0')}</div></div>
                <div class="report-stat-grid enhanced mb-3">
                    ${statCard('平均回复间隔', replyMin, '分钟（双向均值·间隔<24h样本）', '⚡')}
                    ${statCard('双方峰值时段', `${peak.user1 ?? '-'}时 / ${peak.user2 ?? '-'}时`, '各自由消息最多的本地小时（0–23点）', '🕐')}
                    ${statCard('总文本长度', fmt(kw.total_text_length), '字符（仅文本+引用回复，含标点）', '✍️')}
                    ${statCard('发言条数比（用户1/用户2）', (data.basic_stats || {}).interaction_ratio != null ? (data.basic_stats || {}).interaction_ratio : '一方无发言', '用户1条数 ÷ 用户2条数（私聊）', '⚖️')}
                </div>
                ${renderWordCloud('共同聊天词云', words, { group: 'shared', scope: '仅双方私聊文本与引用回复，清洗链接/占位符并去停用词后分词（词频为分词统计次数）' })}
            </section>
        `;
    }

    function renderDuoDistributions(data) {
        return `
            <section class="report-section">
                <h4>时间分布</h4>
                ${scopeNote('仅统计双方一对一私聊消息，按本地时间的小时（0–23点）与星期（周一至周日）汇总条数。')}
                <div class="report-chart-grid">
                    <div class="report-chart-card"><h5>24 小时消息分布</h5>${scopeNote('双方合计条数按小时汇总（含双方收发）', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="duoHourlyChart"></canvas></div></div>
                    <div class="report-chart-card"><h5>星期消息分布</h5>${scopeNote('双方合计条数按星期汇总（周一至周日）', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="duoWeekdayChart"></canvas></div></div>
                </div>
            </section>
        `;
    }

    function renderBasicStats(stats = {}, ga = null) {
        const avgWords = stats.total_messages ? (stats.total_words / stats.total_messages).toFixed(1) : '0.0';
        const pf = stats.private_friends_count ?? stats.friends_count ?? 0;
        const gs = stats.group_sessions_count ?? ga?.total_groups ?? 0;
        const desc = ga
            ? `计入口径：私聊全算 + 群里我发的全算 + ≤${ga.threshold || 80} 人小群他人发言（大群他人消息已排除 ${fmt(ga.excluded_other_messages)} 条）`
            : '总量、方向、私聊和群聊概览';
        return `
            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">📌</span><div><h4>核心概览</h4><p>${escapeHtml(desc)}</p>${scopeNote('条数均按消息条数计；字数为文本/回复/转发字符（含标点，图片表情等计 0）。好友按显示名去重；活跃天数指有计入消息的自然日（非报告总天数），日均消息=计入总条数÷活跃天数。', 'mt-1 mb-0')}</div></div>
                <div class="report-stat-grid enhanced">
                    ${statCard('计入总消息', fmt(stats.total_messages), '条（我发+计入的他人消息）', '💬')}
                    ${statCard('我发的字数', fmt(stats.sent_words ?? 0), '字符（我私聊我发+群里我发，非文本计0）', '🗣️')}
                    ${statCard('计入总字数（我发+收到）', fmt(stats.total_words), '字符（仅计入口径内消息，含标点）', '✍️')}
                    ${statCard('我发送', fmt(stats.sent_messages), `条（私聊 ${fmt(stats.private_sent_messages ?? stats.sent_messages)} + 大小群 ${fmt(stats.group_sent_messages || 0)}）`, '↗️')}
                    ${statCard('我接收', fmt(stats.received_messages), `条（私聊 ${fmt(stats.private_received_messages ?? stats.received_messages)} + 小群 ${fmt(stats.group_received_messages || 0)}，不含大群他人）`, '↙️')}
                    ${statCard('私聊好友数', fmt(pf), '位一对一好友（按显示名去重，不含群）', '👤')}
                    ${statCard('活跃群聊数', fmt(gs), '个群会话（有计入群消息的所有群）', '🏘️')}
                    ${statCard('私聊消息', fmt(stats.private_messages), '条（一对一双方合计，我发+对方）', '💌')}
                    ${statCard('计入群聊消息', fmt(stats.group_messages), '条（全部群我发的 + 小群他人发言）', '👥')}
                    ${statCard('计入平均长度', avgWords, '字/条（分母含图片表情等全部计入消息）', '📏')}
                    ${statCard('日均消息', stats.avg_messages_per_active_day || 0, '条/活跃日（分母仅含有消息的日子）', '📈')}
                </div>
            </section>
        `;
    }

    function renderGroupWaterStats(g = null) {
        if (!g || !g.total_groups) return '';
        const rankN = reportRankLimit;
        const myTopRows = (g.my_top_groups || []).slice(0, rankN).map(item => ({
            title: item.group_name, avatar: item.avatar, user_id: item.user_id,
            meta: `${item.size_label || item.member_count + '人'} · 我占群 ${item.my_share_pct}% · 群内共 ${fmt(item.total_messages)} 条`,
            value: `${fmt(item.my_messages)} 条`
        }));
        const lurkRows = (g.lurk_top_groups || []).slice(0, rankN).map(item => ({
            title: item.group_name, avatar: item.avatar, user_id: item.user_id,
            meta: `${item.size_label || ''} · 群 ${fmt(item.total_messages)} 条 / 我只发 ${fmt(item.my_messages)} 条`,
            value: `${item.my_share_pct}%`
        }));
        const peakDay = g.peak_water_day || {};
        const peakHour = g.peak_water_hour || {};
        return `
            <section class="report-section glass-section water-group-section">
                <div class="section-title">
                    <span class="section-icon">🌊</span>
                    <div><h4>水群观察室</h4><p>你在群里有多能水、又在哪些大群里只潜水不吭声（本模块专门统计全部群内原始消息）</p>${scopeNote('口径提醒：本模块所有指标、榜单与图表均基于全部群的原始消息（包含 >80 人大群他人发言），与上方主口径的排除规则不同。', 'mt-1 mb-0')}</div>
                </div>
                <div class="water-rule-banner">
                    <div><strong>计入规则：${escapeHtml(g.rule_text || '')}</strong>
                    <p>报告期共 ${fmt(g.total_groups)} 个群：&gt;${g.threshold || 80} 人大群 ${fmt(g.large_group_count)} 个、≤${g.threshold || 80} 人小群 ${fmt(g.small_group_count)} 个。上方核心概览用主口径过滤，本模块内全部指标与榜单统计所有群的真实发言情况。${escapeHtml(g.size_source_note || '')}</p></div>
                    <button type="button" class="btn btn-sm btn-primary rounded-pill px-3 text-nowrap" data-open-export-water="1"><i class="bi bi-image me-1"></i>导出水群图片</button>
                </div>
                <div class="report-stat-grid enhanced mb-3">
                    ${statCard('水群浓度', `${g.water_ratio_pct}%`, '我在所有群发言 ÷ 我的全部发言（私聊+群）', '🌊')}
                    ${statCard('我的群发言', fmt(g.my_group_messages), `条（全部群：大群 ${fmt(g.my_group_in_large)} + 小群 ${fmt(g.my_group_in_small)}）`, '🗣️')}
                    ${statCard('水群天数', fmt(g.water_active_days), `个自然日里我至少发过 1 条群消息`, '📅')}
                    ${statCard('最爱水群时段', `${peakHour.hour ?? '-'} 时`, `所有群内该小时我累计发 ${fmt(peakHour.count || 0)} 条`, '⏰')}
                    ${statCard('单日最猛水群', fmt(peakDay.count || 0), `条我发的群消息 · ${escapeHtml(peakDay.date || '-')}`, '🔥')}
                    ${statCard('潜水大群数', fmt(g.lurk_group_count), `个 · 大群且群消息≥100条、我发言占比<1%`, '🤿')}
                </div>
                <div class="water-boards-grid">
                    ${renderGroupRankBoard('我最爱水的群', `按我在群里的发言条数排行 Top ${Math.min(rankN, myTopRows.length)}（含大群）`, myTopRows, '全部群原始消息（含大群）；数值=我发出的条数；「我占群」=我发条数÷该群全部消息条数')}
                    ${renderGroupRankBoard('大群潜水榜', '只看不说：大群消息 ≥100 条，按我的发言占比从低到高', lurkRows, `>${g.threshold || 80} 人大群且群内消息≥100条，按我发占比（我发÷群总消息）升序取前 ${Math.min(rankN, lurkRows.length)} 名（含占比≥1%者）`)}
                </div>
                <div class="report-chart-card water-hourly-card mt-3">
                    <h5>我在群里的 24 小时冒泡节奏</h5>
                    <p class="text-muted small mb-2">只统计我自己发出的群消息（所有群全算，含大小群；按本地 0–23 点小时汇总）</p>
                    <div class="report-canvas-wrap"><canvas id="groupWaterHourlyChart"></canvas></div>
                </div>
            </section>
        `;
    }

    function renderDistributions(stats = {}) {
        return `
            <section class="report-section">
                <h4>分布统计</h4>
                ${scopeNote('基于主口径计入的全部消息（私聊双方+我群发言+≤80人小群，不含大群他人）；百分比均按消息条数计算，与消息字数无关。')}
                <div class="report-chart-grid">
                    <div class="report-chart-card"><h5>平台分布</h5>${scopeNote('按计入消息来源平台（微信/QQ）统计条数占比', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="reportPlatformChart"></canvas></div></div>
                    <div class="report-chart-card"><h5>消息类型</h5>${scopeNote('按原始消息类型标签归类计数（文本、引用回复、图片、表情等分开统计）', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="reportTypeChart"></canvas></div></div>
                </div>
            </section>
        `;
    }

    // ------------------------------------------------------------ 全年聊天日历
    let chatCalendarState = null;

    function parseIsoDate(str) {
        const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(str || ''));
        if (!match) return null;
        return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
    }

    function isoDateKey(date) {
        return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    }

    function weekdayName(date) {
        return ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][date.getDay()];
    }

    function weekdayLongName(label) {
        return ({ '周一': '星期一', '周二': '星期二', '周三': '星期三', '周四': '星期四', '周五': '星期五', '周六': '星期六', '周日': '星期日' })[label] || label || '-';
    }

    function renderChatCalendar(data) {
        const time = data.time_analysis || {};
        const daily = Array.isArray(time.daily_distribution) ? time.daily_distribution : [];
        if (!daily.length) { chatCalendarState = null; return ''; }
        const dailyMap = {};
        let maxCount = 0;
        let totalCount = 0;
        daily.forEach(item => {
            const date = String(item?.date || '').slice(0, 10);
            const count = Number(item?.count || 0);
            if (!date || count <= 0) return;
            dailyMap[date] = { ...item, count };
            if (count > maxCount) maxCount = count;
            totalCount += count;
        });
        const dates = Object.keys(dailyMap).sort();
        if (!dates.length) { chatCalendarState = null; return ''; }
        const period = data.period || {};
        const start = parseIsoDate(period.start_date || data.start_date || dates[0]);
        const end = parseIsoDate(period.end_date || data.end_date || dates[dates.length - 1]);
        if (!start || !end || end < start) { chatCalendarState = null; return ''; }

        const bestDailyByDate = {};
        const bestDaily = data.deep_statistics?.best_friends?.daily || [];
        bestDaily.forEach(item => { if (item && item.date) bestDailyByDate[String(item.date).slice(0, 10)] = item; });

        let longestStreak = Number(data.deep_statistics?.activity?.longest_active_streak_days || 0);
        if (!longestStreak) {
            let streak = 0;
            let prev = null;
            dates.forEach(date => {
                const cur = parseIsoDate(date);
                if (prev && Math.round((cur - prev) / 86400000) === 1) streak += 1;
                else streak = 1;
                if (streak > longestStreak) longestStreak = streak;
                prev = cur;
            });
        }

        // 对齐到周一 ~ 周日，按列（周）渲染
        const gridStart = new Date(start.getFullYear(), start.getMonth(), start.getDate());
        gridStart.setDate(gridStart.getDate() - ((gridStart.getDay() + 6) % 7));
        const gridEnd = new Date(end.getFullYear(), end.getMonth(), end.getDate());
        gridEnd.setDate(gridEnd.getDate() + (6 - ((gridEnd.getDay() + 6) % 7)));
        const totalCells = Math.round((gridEnd - gridStart) / 86400000) + 1;
        const weeks = Math.max(1, Math.round(totalCells / 7));

        const counts = dates.map(date => dailyMap[date].count).sort((a, b) => a - b);
        const quantile = (p) => counts[Math.min(counts.length - 1, Math.max(0, Math.floor(counts.length * p)))] || 1;
        const thresholds = [quantile(0.25), quantile(0.5), quantile(0.75), quantile(0.9)];
        const levelFor = (count) => {
            if (!count) return 0;
            if (count <= thresholds[0]) return 1;
            if (count <= thresholds[1]) return 2;
            if (count <= thresholds[2]) return 3;
            if (count <= thresholds[3]) return 4;
            return 5;
        };

        const monthCells = [];
        let lastMonthKey = '';
        for (let w = 0; w < weeks; w++) {
            let labelDate = null;
            for (let d = 0; d < 7; d++) {
                const cur = new Date(gridStart.getTime() + (w * 7 + d) * 86400000);
                if (cur >= start && cur <= end) { labelDate = cur; break; }
            }
            let label = '';
            if (labelDate) {
                const monthKey = `${labelDate.getFullYear()}-${labelDate.getMonth()}`;
                if (monthKey !== lastMonthKey) {
                    label = `${labelDate.getMonth() + 1}月`;
                    lastMonthKey = monthKey;
                }
            }
            monthCells.push(`<span>${escapeHtml(label)}</span>`);
        }

        const cells = [];
        for (let w = 0; w < weeks; w++) {
            for (let d = 0; d < 7; d++) {
                const cur = new Date(gridStart.getTime() + (w * 7 + d) * 86400000);
                if (cur < start || cur > end) {
                    cells.push('<span class="calendar-cell empty" aria-hidden="true"></span>');
                    continue;
                }
                const key = isoDateKey(cur);
                const item = dailyMap[key];
                const count = item ? item.count : 0;
                const title = item
                    ? `${key} ${weekdayName(cur)} · ${fmt(count)} 条消息`
                    : `${key} ${weekdayName(cur)} · 无消息`;
                cells.push(`<button type="button" class="calendar-cell level-${levelFor(count)}${count ? ' has-data' : ''}" ${count ? `data-calendar-date="${key}"` : 'disabled'} title="${escapeAttr(title)}" aria-label="${escapeAttr(title)}"></button>`);
            }
        }

        const rangeDays = Math.round((end - start) / 86400000) + 1;
        const activeDays = dates.length;
        const sameYear = start.getFullYear() === end.getFullYear();
        const rangeText = sameYear
            ? `${start.getMonth() + 1}月${start.getDate()}日至${end.getMonth() + 1}月${end.getDate()}日`
            : `${start.getFullYear()}年${start.getMonth() + 1}月${start.getDate()}日至${end.getFullYear()}年${end.getMonth() + 1}月${end.getDate()}日`;
        const coverageText = activeDays >= rangeDays ? '每天都有消息' : `共 ${fmt(activeDays)} 天有消息`;
        const isFullYear = rangeDays >= 360;
        const titleText = isFullYear ? '全年聊天日历' : '聊天日历';
        const periodWord = isFullYear ? '全年' : '报告期';

        const busiestDate = dates.reduce((best, date) => (dailyMap[date].count > dailyMap[best].count ? date : best), dates[0]);
        const busiestItem = dailyMap[busiestDate];
        const busiestDateObj = parseIsoDate(busiestDate);
        const busiestShare = totalCount ? ((busiestItem.count / totalCount) * 100).toFixed(1) : '0.0';
        const busiestLabel = busiestDateObj
            ? (sameYear ? `${busiestDateObj.getMonth() + 1}月${busiestDateObj.getDate()}日` : `${busiestDateObj.getFullYear()}年${busiestDateObj.getMonth() + 1}月${busiestDateObj.getDate()}日`)
            : busiestDate;

        let weekdays = Array.isArray(time.weekday_distribution) ? time.weekday_distribution.filter(item => Number(item?.count || 0) > 0) : [];
        if (!weekdays.length) {
            // 旧版报告可能缺少 weekday_distribution，按 daily_distribution 现算
            const weekdayTotals = { '周一': 0, '周二': 0, '周三': 0, '周四': 0, '周五': 0, '周六': 0, '周日': 0 };
            dates.forEach(date => {
                const dt = parseIsoDate(date);
                if (!dt) return;
                const key = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][dt.getDay()];
                weekdayTotals[key] += dailyMap[date].count;
            });
            weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map(weekday => ({ weekday, count: weekdayTotals[weekday] }));
        }
        const activeWeekday = weekdays.reduce((best, item) => (Number(item?.count || 0) > Number(best?.count || 0) ? item : best), weekdays[0] || null);

        chatCalendarState = { dailyMap, totalCount, maxCount, bestDailyByDate, selected: '' };

        const gridColumns = `grid-template-columns: repeat(${weeks}, 13px)`;
        return `
            <section class="report-section glass-section calendar-section">
                <div class="calendar-hero">
                    <div class="calendar-kicker">日历</div>
                    <h3>最长连续 <span>${fmt(longestStreak)}</span> 天</h3>
                    <p>${escapeHtml(rangeText)}，${coverageText}。</p>
                </div>
                <div class="calendar-card">
                    <div class="calendar-card-head">
                        <h5>${titleText}</h5>
                        <span class="calendar-card-sub">${sameYear ? `${start.getFullYear()} 年` : `${start.getFullYear()}–${end.getFullYear()} 年`} · ${fmt(rangeDays)} 天</span>
                    </div>
                    ${scopeNote('口径：主口径计入的消息按自然日（本地日期）汇总条数，含我群发言与小群他人发言；色阶按有消息日条数分位划分（非固定条数阈值），颜色越深代表当天计入消息越多；连续天数按自然日不间断计算。单日弹窗中的字数为字符数（含标点，非文本计0），「当天私聊最常聊」仅按一对一私聊统计。', 'calendar-scope-note')}
                    <div class="calendar-scroll">
                        <div class="calendar-inner">
                            <div class="calendar-months" style="${gridColumns}">${monthCells.join('')}</div>
                            <div class="calendar-grid" style="${gridColumns}">${cells.join('')}</div>
                        </div>
                    </div>
                    <div class="calendar-foot">
                        <div class="calendar-hint" id="calendarDayDetail">选择有消息的日期查看详情</div>
                        <div class="calendar-legend" aria-label="消息数量图例">
                            <span>少</span>
                            <i class="calendar-swatch level-0"></i>
                            <i class="calendar-swatch level-1"></i>
                            <i class="calendar-swatch level-2"></i>
                            <i class="calendar-swatch level-3"></i>
                            <i class="calendar-swatch level-4"></i>
                            <i class="calendar-swatch level-5"></i>
                            <span>多</span>
                        </div>
                    </div>
                </div>
                <div class="calendar-summary-grid">
                    <div class="calendar-summary-card">
                        <span class="calendar-summary-label">消息最多的一天</span>
                        <div class="calendar-summary-main">
                            <strong>${escapeHtml(busiestLabel)}</strong>
                            <button type="button" class="calendar-random-btn" data-calendar-random="1"><i class="bi bi-shuffle"></i>随机一天</button>
                        </div>
                        <p>${fmt(busiestItem.count)} 条计入消息，占${periodWord}计入条数 ${busiestShare}%</p>
                    </div>
                    <div class="calendar-summary-card">
                        <span class="calendar-summary-label">最活跃的星期</span>
                        <div class="calendar-summary-main"><strong>${escapeHtml(weekdayLongName(activeWeekday?.weekday))}</strong></div>
                        <p>${periodWord}累计 ${fmt(activeWeekday?.count || 0)} 条计入消息</p>
                    </div>
                </div>
            </section>
        `;
    }

    function resetCalendarDetail() {
        const host = document.getElementById('calendarDayDetail');
        if (host) host.innerHTML = '选择有消息的日期查看详情';
        document.querySelectorAll('.calendar-cell.selected').forEach(el => el.classList.remove('selected'));
        if (chatCalendarState) chatCalendarState.selected = '';
    }

    function showCalendarDayDetail(date) {
        if (!chatCalendarState || !date) return;
        const item = chatCalendarState.dailyMap[date];
        const host = document.getElementById('calendarDayDetail');
        if (!item || !host) return;
        if (document.body.classList.contains('embedded-report') && window.chrome?.webview) {
            window.chrome.webview.postMessage({ kind: 'day', date, item, best: chatCalendarState.bestDailyByDate[date], total: chatCalendarState.totalCount });
            return;
        }
        chatCalendarState.selected = date;
        const dt = parseIsoDate(date);
        const best = chatCalendarState.bestDailyByDate[date];
        const share = chatCalendarState.totalCount ? ((item.count / chatCalendarState.totalCount) * 100).toFixed(1) : '0.0';
        const hasWords = item.words !== undefined && item.words !== null;
        const parts = [
            `<span>消息 <b>${fmt(item.count)}</b> 条</span>`,
            hasWords ? `<span>字数 <b>${fmt(item.words)}</b></span>` : '',
            item.wechat ? `<span>微信 <b>${fmt(item.wechat)}</b></span>` : '',
            item.qq ? `<span>QQ <b>${fmt(item.qq)}</b></span>` : '',
            `<span>占比 <b>${share}%</b></span>`,
            best ? `<span>当天私聊最常聊 <b>${escapeHtml(best.friend_name || '未知')}</b>（${fmt(best.count)} 条）</span>` : ''
        ].filter(Boolean).join('');
        const label = dt ? `${dt.getFullYear()}年${dt.getMonth() + 1}月${dt.getDate()}日 ${weekdayName(dt)}` : date;
        host.innerHTML = `
            <div class="calendar-detail">
                <div class="calendar-detail-head">
                    <strong>${escapeHtml(label)}</strong>
                    <button type="button" class="calendar-detail-close" data-calendar-close="1" aria-label="关闭详情"><i class="bi bi-x-lg"></i></button>
                </div>
                <div class="calendar-detail-stats">${parts}</div>
            </div>`;
        document.querySelectorAll('.calendar-cell.selected').forEach(el => el.classList.remove('selected'));
        const cell = document.querySelector(`.calendar-cell[data-calendar-date="${date}"]`);
        if (cell) cell.classList.add('selected');
    }

    function pickRandomCalendarDay() {
        if (!chatCalendarState) return;
        const dates = Object.keys(chatCalendarState.dailyMap);
        if (!dates.length) return;
        showCalendarDayDetail(dates[Math.floor(Math.random() * dates.length)]);
    }

    function renderTimeAnalysis(time = {}) {
        const monthly = time.monthly_distribution || [];
        const daily = time.daily_distribution || [];
        return `
            <section class="report-section">
                <h4>时间趋势</h4>
                ${scopeNote('主口径计入的全部消息（私聊双方+我群发言+≤80人小群，不含大群他人）按时间戳本地时间汇总，纵轴均为消息条数。')}
                <div class="report-chart-card mb-3"><h5>24 小时活跃曲线</h5>${scopeNote('按 0–23 点小时汇总所有计入消息条数（不是仅我发的消息）', 'chart-scope-inline')}<div class="report-canvas-wrap wide"><canvas id="reportHourlyChart"></canvas></div></div>
                <div class="report-chart-card"><h5>月度趋势</h5>${scopeNote('按自然月汇总计入消息条数；首月或末月不足整月时数值偏低属正常', 'chart-scope-inline')}<div class="report-canvas-wrap wide"><canvas id="reportMonthlyChart"></canvas></div></div>
                <div class="text-muted small mt-2">覆盖 ${fmt(daily.length)} 个活跃日期，${fmt(monthly.length)} 个月份。</div>
            </section>
        `;
    }

    function renderDeepStatistics(deep = {}) {
        if (!deep || Object.keys(deep).length === 0) return '';
        const length = deep.message_length || {};
        const best = deep.best_friends || {};
        const reply = deep.reply_time || {};
        const vocab = deep.vocabulary || {};
        const conversation = deep.conversation || {};
        const withAvatar = (name, uid) => avatarMetaFor(name, uid);
        return `
            <section class="report-section glass-section deep-section">
                <div class="section-title"><span class="section-icon">🧠</span><div><h4>深度洞察</h4><p>聊天节奏、回复速度、挚友变化与高频词云</p>${scopeNote('句长与「计入平均长度」不同：这里只把文本(text)与引用回复(reply)纳入分母（字符含标点，图片/表情/语音不计）。下方挚友、回复与爆发榜单均只看一对一私聊。', 'mt-1 mb-0')}</div></div>
                <div class="report-stat-grid mb-3 enhanced insight-stat-grid">
                    ${statCard('平均字数', length.overall?.avg || 0, '字符/条（文本+引用回复，含我发与他人）', '📏')}
                    ${statCard('我的均长', length.sent?.avg || 0, '字符/条（我发的文本+引用回复）', '🙋')}
                    ${statCard('对方均长', length.received?.avg || 0, '字符/条（私聊对方+小群他人的文本回复）', '🧑')}
                    ${statCard('最长连续活跃', deep.activity?.longest_active_streak_days || 0, '天（计入口径消息·自然日不间断）', '🔥')}
                    ${statCard('我平均回复', reply.my_reply?.overall?.avg_text || '0秒', '仅私聊我回复对方·间隔0–24h样本均值', '⚡')}
                </div>
                <div class="insight-layout">
                    <div class="insight-column">
                        ${renderInsightList('月度聊天挚友', '每月互动最密集的人', (best.monthly || []).map(x => ({ title: x.friend_name, ...withAvatar(x.friend_name, x.user_id), meta: x.month, value: fmt(x.count) + ' 条' })), '仅一对一私聊；每月内双方互动总条数（我发+对方）最高的好友')}
                        ${renderInsightList('24小时常聊对象', '每个小时最容易聊到的人', (best.hourly || []).map(x => ({ title: x.friend_name, ...avatarMetaFor(x.friend_name, x.user_id), meta: `${x.hour}时`, value: fmt(x.count) + ' 条' })), '仅一对一私聊；跨全部日期汇总每个小时（0–23点）双方互动条数，取最高者')}
                    </div>
                    <div class="insight-column">
                        ${renderInsightList('回复速度排行（我）', '我回复最快的聊天对象', (reply.my_reply?.ranking || []).slice(0, reportRankLimit).map(x => ({ title: x.friend_name, ...avatarMetaFor(x.friend_name, x.user_id), meta: `中位 ${x.median_text}`, value: x.avg_text })), '仅一对一私聊；相邻反向发言且 0<间隔<24小时 计为一次有效回复，按平均间隔升序，未设最低样本数门槛')}
                        ${renderInsightList('连续对话爆发', '短时间内连续互动最多的对话', (conversation.burst_rankings || []).slice(0, reportRankLimit).map(x => ({ title: x.friend_name, ...avatarMetaFor(x.friend_name, x.user_id), meta: `总计 ${fmt(x.message_count)} 条`, value: fmt(x.max_continuous_messages) + ' 连' })), '仅一对一私聊；相邻消息间隔≤30分钟视为同一段连续对话，取该好友单段最大条数；右侧「总计」为其全部私聊条数')}
                    </div>
                </div>
                <div class="wordcloud-grid mt-3">
                    ${renderWordCloud('聊天词云', vocab.all_keywords || [], { group: 'all', scope: '主口径计入消息中的文本/引用回复（含我发与小群他人），清洗后分词' })}
                    ${renderWordCloud('我的词云', vocab.sent_keywords || [], { group: 'sent', scope: '仅我发出的文本/引用回复（私聊+大小群我的发言），清洗后分词' })}
                </div>
            </section>
        `;
    }

    function renderSocialAnalysis(social = {}) {
        const rankings = social.rankings || [];
        const sentRanking = enrichRankItems(social.by_sent || [], rankings, 'value', '条');
        const receivedRanking = enrichRankItems(social.by_received || [], rankings, 'value', '条');
        const wordRanking = enrichRankItems(social.by_words || [], rankings, 'value', '字');
        const activeRanking = rankings.slice(0, reportRankLimit).map(item => {
            const am = avatarMetaFor(item.friend_name, item.user_id, item.avatar);
            return { ...item, ...am, valueText: `${fmt(item.message_count)} 条` };
        });
        const highRatio = (social.high_send_ratio || []).filter(item => {
            const total = (item.sent_count != null || item.received_count != null)
                ? Number(item.sent_count || 0) + Number(item.received_count || 0)
                : Number(item.message_count || 0);
            return total > 150;
        }).slice(0, reportRankLimit).map(item => {
            const meta = findRankingMeta(rankings, item.friend_name, item.user_id);
            return {
                ...meta, ...item,
                avatar: item.avatar || meta.avatar || '',
                user_id: item.user_id || meta.user_id || null,
                valueText: `${item.sent_ratio || 0}%`
            };
        });
        // 他最主动：优先用新字段 high_receive_ratio；旧报告退回 low_send_ratio 折算并按 >150 条过滤
        const receiveSource = (social.high_receive_ratio && social.high_receive_ratio.length)
            ? social.high_receive_ratio
            : (social.low_send_ratio || []).map(item => ({
                ...item,
                received_ratio: item.received_ratio != null
                    ? item.received_ratio
                    : Math.round((100 - Number(item.sent_ratio || 0)) * 100) / 100
            })).sort((a, b) => Number(b.received_ratio || 0) - Number(a.received_ratio || 0));
        const highReceiveRatio = receiveSource.filter(item => {
            const total = (item.sent_count != null || item.received_count != null)
                ? Number(item.sent_count || 0) + Number(item.received_count || 0)
                : Number(item.message_count || 0);
            return total > 150;
        }).slice(0, reportRankLimit).map(item => {
            const meta = findRankingMeta(rankings, item.friend_name, item.user_id);
            const receivedRatio = item.received_ratio != null
                ? item.received_ratio
                : Math.round((100 - Number(item.sent_ratio || 0)) * 100) / 100;
            return {
                ...meta, ...item,
                avatar: item.avatar || meta.avatar || '',
                user_id: item.user_id || meta.user_id || null,
                valueText: `${receivedRatio}%`
            };
        });
        const groupRanking = (social.group_rankings || []).slice(0, reportRankLimit).map(item => ({
            ...item,
            title: item.group_name,
            meta: `群聊 · ${fmt(item.word_count || 0)} 字`,
            value: `${fmt(item.message_count)} 条`
        }));
        return `
            <section class="report-section glass-section social-section">
                <div class="section-title"><span class="section-icon">🏆</span><div><h4>好友排行</h4><p>按消息量、收发条数、字数和主动度分别统计</p>${scopeNote('除右下角「群聊热度」外，其余六张好友榜单均只统计一对一私聊（不含任何群聊消息）；「文字最多」是双方合计字数而非仅我发的字数。同一人的 QQ / 微信账号已按实名与昵称合并计算，不再按平台拆成两条。', 'mt-1 mb-0')}</div></div>
                <div class="rank-board-grid">
                    ${renderRankBoard('互动最多', '按私聊总消息数排序', activeRanking, '仅一对一私聊 · 数值=我发+对方合计条数（同一人 QQ/微信已合并）')}
                    ${renderRankBoard('我发送最多', '我主动发出的消息最多', sentRanking, '仅一对一私聊 · 数值=仅我发出的私聊条数（同一人 QQ/微信已合并）')}
                    ${renderRankBoard('我接收最多', '对方发给我的消息最多', receivedRanking, '仅一对一私聊 · 数值=对方发来的私聊条数（同一人 QQ/微信已合并）')}
                    ${renderRankBoard('文字最多', '双方合计聊天字数最高', wordRanking, '仅一对一私聊 · 数值=我发+对方文本/回复/转发字符（含标点），非仅我发（同一人 QQ/微信已合并）')}
                    ${renderRankBoard('我最主动', '发送占比最高', highRatio, '仅一对一私聊 · 我发条数÷双方总条数，默认仅统计双方合计超过 150 条的好友（小样本不计入）；同一人 QQ/微信已合并')}
                    ${renderRankBoard('他最主动', '对方发送占比最高', highReceiveRatio, '仅一对一私聊 · 对方发条数÷双方总条数，默认仅统计双方合计超过 150 条的好友（小样本不计入）；同一人 QQ/微信已合并')}
                    ${renderGroupRankBoard('群聊热度', '主口径计入的群消息量排行', groupRanking, '按主口径计入的群消息（全部群我发的+≤80人小群他人，不含大群他人）；下方字数为这部分合计字数')}
                </div>
            </section>
        `;
    }


    function renderFullDataDetails(data) {
        const time = data.time_analysis || {};
        const daily = time.daily_distribution || [];
        const monthly = time.monthly_distribution || [];
        return `
            <section class="report-section">
                <h4>完整明细数据</h4>
                ${scopeNote('表格中的「消息数」均为主口径计入的消息条数（含我发的群消息与小群他人发言，不含大群他人），非仅我发的条数。')}
                <div class="detail-grid">
                    ${renderMiniTable('月度分布', ['月份', '消息数'], monthly.map(item => [item.month, fmt(item.count)]).slice(0, 36), '按自然月汇总计入消息条数（最多展示前 36 个月记录）')}
                    ${renderMiniTable('日度分布（前 60 天）', ['日期', '消息数'], daily.map(item => [item.date, fmt(item.count)]).slice(0, 60), '按有计入消息的日期列出（仅显示有消息的日子，最多展示前 60 个活跃日）')}
            </section>
        `;
    }

    function renderMiniTable(title, headers, rows, scope = '') {
        return `
            <div class="mini-table-card modern-mini-card">
                <h5>${title}</h5>
                ${scopeNote(scope, 'mb-2')}
                <div class="table-responsive">
                    <table class="table table-sm align-middle">
                        <thead><tr>${headers.map(header => `<th>${escapeHtml(header)}</th>`).join('')}</tr></thead>
                        <tbody>${rows.length ? rows.map(row => `<tr>${row.map(cell => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`).join('') : `<tr><td colspan="${headers.length}" class="text-muted text-center">暂无数据</td></tr>`}</tbody>
                    </table>
                </div>
            </div>
        `;
    }

    function renderInsightList(title, subtitle, rows, scope = '') {
        return `
            <div class="insight-card">
                <div class="insight-card-head"><div><h5>${escapeHtml(title)}</h5><p>${escapeHtml(subtitle)}</p>${scope ? scopeNote(scope, 'insight-scope-note') : ''}</div></div>
                <div class="insight-list">
                    ${rows.length ? rows.map((row, index) => `
                        <div class="insight-row">
                            <div class="insight-lead"><span class="rank-pill soft">${index + 1}</span>${renderAvatar(row.avatar, row.title, row.user_id, 'sm')}</div>
                            <div class="insight-row-main"><strong>${escapeHtml(row.title || '未知')}</strong><small>${escapeHtml(row.meta || '')}</small></div>
                            <em>${escapeHtml(row.value || '-')}</em>
                        </div>
                    `).join('') : '<div class="empty-mini">暂无数据</div>'}
                </div>
            </div>
        `;
    }

    function renderWordCloud(title, words, options = {}) {
        const group = options.group || '';
        const items = (words || []).filter(item => {
            const w = String(item?.word || item?.name || '').trim();
            if (w.length < 2 || w.length > 14 || /^\d+$/.test(w)) return false;
            if (/^[A-Za-z0-9]{12,}$/.test(w) || /^(https?|www|jpg|jpeg|png|mp4?|cn|com)$/i.test(w) || w.includes('&#')) return false;
            return true;
        }).slice(0, 46).map(item => ({
            ...item,
            cloudWeight: Number(item.frequency ?? item.count ?? item.weight ?? 1)
        }));
        const weights = items.map(item => item.cloudWeight).filter(value => Number.isFinite(value) && value > 0);
        const max = Math.max(...weights, 1);
        const min = Math.min(...weights, max);
        const groupLabel = group === 'sent' ? '仅我发出的' : group === 'shared' ? '双方共同私聊的' : '主口径计入范围内的';
        const scopeText = `${options.scope || `${groupLabel}文本/引用回复经清洗分词（去停用词，超约100万字符均匀抽样）`}。词频按分词结果统计，原句按连续文字匹配，两者的数量可能不同。`;
        return `
            <div class="wordcloud-card">
                <div class="insight-card-head"><div><h5>${escapeHtml(title)}</h5><p>字号越大，出现频率越高<span class="screen-hint"> · 点击词语查看原句</span></p>${scopeNote(scopeText, 'insight-scope-note')}</div></div>
                <div class="wordcloud">
                    ${items.length ? items.map((item, index) => {
                        const weight = Number.isFinite(item.cloudWeight) && item.cloudWeight > 0 ? item.cloudWeight : 1;
                        const ratio = max === min ? (index === 0 ? 1 : .35) : (Math.log(weight + 1) - Math.log(min + 1)) / Math.max(0.0001, Math.log(max + 1) - Math.log(min + 1));
                        const size = 12 + ratio * 34;
                        const opacity = .52 + ratio * .48;
                        const rotate = [-6, 4, 0, -3, 6][index % 5];
                        const word = item.word || item.name || '';
                        const clickable = Boolean(group);
                        return `<span class="word-token tone-${index % 6}${clickable ? ' clickable' : ''}" ${clickable ? `role="button" tabindex="0" data-word="${escapeAttr(word)}" data-word-group="${escapeAttr(group)}" data-cloud-title="${escapeAttr(title)}"` : ''} title="${clickable ? `频率 ${escapeAttr(weight)} · 点击查看原句` : `频率 ${escapeAttr(weight)}`}" style="font-size:${size.toFixed(1)}px;opacity:${opacity.toFixed(2)};transform:rotate(${rotate}deg)">${escapeHtml(word)}</span>`;
                    }).join('') : '<span class="empty-mini">暂无词语数据</span>'}
                </div>
            </div>
        `;
    }

    // ------------------------------------------------------------ 词云原句模态框
    let wordModalState = { word: '', group: 'all', title: '', offset: 0, total: 0, loaded: 0, loading: false, token: 0 };

    function ensureWordSentencesModal() {
        let modal = document.getElementById('wordSentencesModal');
        if (modal) return modal;
        modal = document.createElement('div');
        modal.id = 'wordSentencesModal';
        modal.className = 'word-sentences-modal';
        modal.hidden = true;
        modal.innerHTML = `
            <div class="word-sentences-backdrop" data-word-close="1"></div>
            <div class="word-sentences-dialog" role="dialog" aria-modal="true" aria-labelledby="wordSentencesTitle">
                <div class="word-sentences-head">
                    <div style="min-width:0">
                        <h4 id="wordSentencesTitle">原句</h4>
                        <p id="wordSentencesSubtitle"></p>
                    </div>
                    <button type="button" class="btn btn-sm btn-outline-secondary" data-word-close="1" aria-label="关闭"><i class="bi bi-x-lg"></i></button>
                </div>
                <div class="scope-note word-sentences-scope" id="wordSentencesScope"><i class="bi bi-info-circle"></i><span></span></div>
                <div class="word-sentences-body" id="wordSentencesBody"></div>
                <div class="word-sentences-foot" id="wordSentencesFoot"></div>
            </div>`;
        document.body.appendChild(modal);
        modal.addEventListener('click', (event) => {
            if (event.target.closest('[data-word-close]')) {
                closeWordSentencesModal();
                return;
            }
            if (event.target.closest('#wordSentencesMore')) {
                fetchWordSentencesPage();
            }
        });
        return modal;
    }

    function escapeRegExp(text) {
        return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }

    function highlightWord(text, word) {
        const escaped = escapeHtml(text || '');
        if (!word) return escaped;
        const needle = escapeHtml(word);
        try {
            return escaped.replace(new RegExp(escapeRegExp(needle), 'gi'), match => `<mark>${match}</mark>`);
        } catch (e) {
            return escaped;
        }
    }

    function renderWordSentenceRow(item) {
        const platform = item.platform === 'wechat' ? '微信' : item.platform === 'qq' ? 'QQ' : (item.platform || '');
        const chatType = item.chat_type === 'group' ? '群聊' : (item.chat_type === 'private' ? '私聊' : '');
        const metaParts = [item.chat_name || '', chatType, platform].filter(Boolean);
        return `
            <div class="word-sentence-row">
                <div class="word-sentence-meta">
                    <span class="word-sentence-sender${item.is_self ? ' self' : ''}">${escapeHtml(item.sender_name || (item.is_self ? '我' : '未知'))}</span>
                    <span class="word-sentence-chat">${escapeHtml(metaParts.join(' · '))}</span>
                    <time>${escapeHtml(formatDate(item.timestamp))}</time>
                </div>
                <div class="word-sentence-text">${highlightWord(item.message, wordModalState.word)}</div>
            </div>`;
    }

    function closeWordSentencesModal() {
        const modal = document.getElementById('wordSentencesModal');
        if (modal) modal.hidden = true;
        document.body.classList.remove('word-modal-open');
        wordModalState = { word: '', group: 'all', title: '', offset: 0, total: 0, loaded: 0, loading: false, token: 0 };
    }

    async function fetchWordSentencesPage() {
        const state = wordModalState;
        if (state.loading) return;
        const modal = document.getElementById('wordSentencesModal');
        if (!modal) return;
        const token = state.token;
        state.loading = true;
        const params = new URLSearchParams({
            word: state.word,
            group: state.group,
            limit: '100',
            offset: String(state.offset)
        });
        try {
            const data = await api(`/api/reports/${encodeURIComponent(window.REPORT_ID)}/word-sentences?${params.toString()}`);
            if (token !== wordModalState.token) return;
            const rows = Array.isArray(data.sentences) ? data.sentences : [];
            state.total = Number(data.total || 0);
            state.offset += rows.length;
            state.loaded += rows.length;
            const body = modal.querySelector('#wordSentencesBody');
            if (state.offset === rows.length) {
                body.innerHTML = rows.length ? '' : `<div class="word-sentences-empty">报告时间范围内没有找到包含「${escapeHtml(state.word)}」的消息。</div>`;
            }
            if (rows.length) {
                body.insertAdjacentHTML('beforeend', rows.map(renderWordSentenceRow).join(''));
            }
            modal.querySelector('#wordSentencesSubtitle').textContent = `${state.title || ''} · 共 ${fmt(state.total)} 条 · 已显示 ${fmt(state.loaded)} 条`;
            const foot = modal.querySelector('#wordSentencesFoot');
            if (state.loaded < state.total) {
                foot.innerHTML = `<button type="button" class="btn btn-sm btn-primary" id="wordSentencesMore">加载更多（剩余 ${fmt(state.total - state.loaded)} 条）</button>`;
            } else {
                foot.innerHTML = `<span class="text-muted small">已显示全部 ${fmt(state.total)} 条</span>`;
            }
        } catch (error) {
            if (token !== wordModalState.token) return;
            const body = modal.querySelector('#wordSentencesBody');
            if (state.offset === 0) body.innerHTML = `<div class="word-sentences-empty text-danger">查询失败：${escapeHtml(error.message || '未知错误')}</div>`;
            const foot = modal.querySelector('#wordSentencesFoot');
            foot.innerHTML = `<button type="button" class="btn btn-sm btn-outline-secondary" id="wordSentencesMore">重试</button>`;
        } finally {
            if (token === wordModalState.token) state.loading = false;
        }
    }

    function openWordSentences(word, group, cloudTitle) {
        if (document.body.classList.contains('embedded-report') && window.chrome?.webview) {
            window.chrome.webview.postMessage({ kind: 'word', word, group, cloudTitle });
            return;
        }
        const reportId = window.REPORT_ID;
        if (!reportId || reportId === 'inline') {
            toast('该报告未持久化，无法查询原句', 'warning');
            return;
        }
        const modal = ensureWordSentencesModal();
        const state = wordModalState;
        state.token += 1;
        state.word = word;
        state.group = group || 'all';
        state.title = cloudTitle || '';
        state.offset = 0;
        state.total = 0;
        state.loaded = 0;
        state.loading = false;
        modal.hidden = false;
        document.body.classList.add('word-modal-open');
        modal.querySelector('#wordSentencesTitle').innerHTML = `「${escapeHtml(word)}」出现的句子`;
        modal.querySelector('#wordSentencesSubtitle').textContent = `${cloudTitle || ''} · 正在查询...`;
        const modalScopeEl = modal.querySelector('#wordSentencesScope span');
        if (modalScopeEl) {
            const g = state.group;
            const curData = window.__CURRENT_REPORT_DATA__ || {};
            const isGroupReport = curData.report_type === 'group' || Boolean(curData.group_info && curData.member_rankings);
            if (isGroupReport) {
                const gInfo = curData.group_info || {};
                const gMerged = Boolean(gInfo.is_merged);
                const gCount = gInfo.merged_count || (gInfo.merged_groups || []).length || 2;
                const gScopePrefix = gMerged
                    ? `群聊合并年报原句检索口径：报告时间段内、所合并的 ${gCount} 个群内`
                    : '群年报原句检索口径：报告时间段内、本群内';
                modalScopeEl.textContent = g === 'sent'
                    ? `${gScopePrefix}、原文包含该词子串的文本与引用回复，且仅由「我」发出（不包含其他私聊或其他群）。词云上的数字为清洗分词与抽样后的次数，与子串匹配条数口径不同。`
                    : g === 'received'
                        ? `${gScopePrefix}、原文包含该词子串且非我发出的文本与引用回复（${gMerged ? '合并后全部群友发言' : '该群全部群友发言'}、不按 80 人过滤${gMerged ? '；每条原句下方标注所属群聊' : ''}）。子串匹配条数与清洗分词后的词频数字不完全一致属正常。`
                        : `${gScopePrefix}全部成员（含我）原文包含该词子串的文本与引用回复${gMerged ? '，每条原句下方标注所属群聊' : ''}。词云词频为清洗去停用词、去链接占位符并抽样后的分词次数，此处条数为子串匹配数，两者口径不同。`;
            } else {
            modalScopeEl.textContent = g === 'sent'
                ? '原句检索口径：报告时间段内、原文包含该词子串的文本与引用回复（仅我发出的，含私聊和所有大小群的我的发言）。词云上的数字是清洗分词并均匀抽样后的统计次数，两者口径不同，此处条数可能多于或少于词频。'
                : g === 'received'
                    ? '原句检索口径：报告时间段内、原文包含该词子串的「私聊对方」文本与引用回复（不含任何群消息）。注意上方「对方/接收词云」的词频可能还计入≤80人小群他人发言，因此这里查到的条数会少于词云所覆盖的范围。'
                    : g === 'shared'
                        ? '原句检索口径：你与对方的一对一私聊会话内、报告时间段内原文包含该词子串的文本与引用回复；词频数字为清洗分词统计值，按子串匹配的原句条数可能与其略有差异。'
                        : '原句检索口径：报告时间段内、原文包含该词子串的全部文本与引用回复（包含大群他人发言，未按 80 人群规则过滤）。词云词频为清洗分词与抽样后的统计值，因此原句条数通常与词频数字不一致。';
            }
        }
        modal.querySelector('#wordSentencesBody').innerHTML = '<div class="word-sentences-empty"><span class="spinner-border spinner-border-sm text-primary me-2" role="status"></span>正在查找包含该词的消息...</div>';
        modal.querySelector('#wordSentencesFoot').innerHTML = '';
        const body = modal.querySelector('#wordSentencesBody');
        body.scrollTop = 0;
        fetchWordSentencesPage();
    }

    function renderRankBoard(title, subtitle, rows, scope = '') {
        return `
            <div class="rank-board-card">
                <div class="rank-board-head"><div><h5>${escapeHtml(title)}</h5><p>${escapeHtml(subtitle)}</p>${scope ? scopeNote(scope, 'insight-scope-note') : ''}</div></div>
                <div class="rank-board-list">
                    ${rows.length ? rows.slice(0, reportRankLimit).map((item, index) => `
                        <div class="rank-board-row ${index < 3 ? 'top' : ''}">
                            <span class="rank-pill">${index + 1}</span>
                            ${renderFriendCell(item)}
                            <strong>${escapeHtml(item.valueText || item.displayValue || fmt(item.value || item.message_count || 0))}</strong>
                        </div>
                    `).join('') : '<div class="empty-mini">暂无榜单数据</div>'}
                </div>
            </div>
        `;
    }

    function renderGroupRankBoard(title, subtitle, rows, scope = '') {
        return `
            <div class="rank-board-card">
                <div class="rank-board-head"><div><h5>${escapeHtml(title)}</h5><p>${escapeHtml(subtitle)}</p>${scopeNote(scope || subtitle, 'insight-scope-note')}</div></div>
                <div class="rank-board-list compact">
                    ${rows.length ? rows.map((item, index) => `
                        <div class="rank-board-row">
                            <span class="rank-pill">${index + 1}</span>
                            <div class="group-rank-cell">${renderAvatar(item.avatar, item.title || item.group_name, item.user_id, 'sm')}<div class="group-rank-name"><strong>${escapeHtml(item.title || item.group_name || '未知群聊')}</strong><small>${escapeHtml(item.meta || '')}</small></div></div>
                            <strong>${escapeHtml(item.value || '-')}</strong>
                        </div>
                    `).join('') : '<div class="empty-mini">暂无群聊数据</div>'}
                </div>
            </div>
        `;
    }

    function enrichRankItems(rows, rankings, valueKey = 'value', unit = '') {
        return (rows || []).slice(0, reportRankLimit).map(row => {
            const meta = findRankingMeta(rankings, row.friend_name, row.user_id);
            const value = row[valueKey] ?? row.value ?? row.message_count ?? 0;
            const merged = { ...meta, ...row };
            if (!row.avatar) merged.avatar = meta.avatar || '';
            if (!row.user_id) merged.user_id = meta.user_id || null;
            if (!row.platforms && meta.platforms) merged.platforms = meta.platforms;
            merged.valueText = `${fmt(value)}${unit ? ' ' + unit : ''}`;
            return merged;
        });
    }

    function findRankingMeta(rankings, friendName, userId) {
        const list = rankings || [];
        let found = null;
        if (userId) {
            found = list.find(item => item && (item.user_id === userId || String(item.user_id) === String(userId)));
        }
        if (!found) {
            found = list.find(item => item && item.friend_name === friendName && (item.avatar || item.user_id))
                || list.find(item => item && item.friend_name === friendName);
        }
        if (found) {
            return {
                friend_name: found.friend_name || friendName || '未知',
                user_id: found.user_id || (userId || null),
                avatar: found.avatar || (found.user_id ? `/api/users/${encodeURIComponent(found.user_id)}/avatar` : '') || avatarMetaFor(friendName).avatar,
                platforms: found.platforms || ''
            };
        }
        return { friend_name: friendName || '未知', platforms: '', ...avatarMetaFor(friendName, userId) };
    }

    function renderFriendCell(item) {
        const name = item.friend_name || item.name || '未知';
        const plat = String(item.platforms || item.platform || '').split('+').filter(Boolean)
            .map(p => p === 'wechat' ? '微信' : p === 'qq' ? 'QQ' : p).join(' + ');
        return `<div class="report-friend-cell">${renderAvatar(item.avatar, name, item.user_id)}<div style="min-width:0;"><strong>${escapeHtml(name)}</strong><small>${escapeHtml(plat)}</small></div></div>`;
    }

    function renderAvatar(url, name, userId, sizeClass = '') {
        const initialText = (name || '?').slice(0, 1) || '?';
        const initial = escapeHtml(initialText);
        const canonical = userId ? `/api/users/${encodeURIComponent(userId)}/avatar` : '';
        let safeUrl = String(url || '');
        const isAllowed = safeUrl.startsWith('http://') || safeUrl.startsWith('https://') || safeUrl.startsWith('data:image/') || safeUrl.startsWith('/');
        if (!isAllowed) safeUrl = canonical;
        const cls = `report-avatar${sizeClass ? ' ' + sizeClass : ''}`;
        if (safeUrl) {
            return `<img class="${cls}" src="${escapeAttr(safeUrl)}" alt="${escapeAttr(initialText)}" referrerpolicy="no-referrer" decoding="async" data-initial="${escapeAttr(initialText)}" data-uid="${escapeAttr(userId || '')}" data-size-class="${escapeAttr(sizeClass)}" onerror="handleReportAvatarError(this)">`;
        }
        return `<span class="${cls} fallback">${initial}</span>`;
    }

    window.handleReportAvatarError = function(img) {
        if (!img || !img.dataset) return;
        const canonical = img.dataset.uid ? `/api/users/${encodeURIComponent(img.dataset.uid)}/avatar` : '';
        if (canonical && img.getAttribute('src') !== canonical && img.dataset.retried !== '1') {
            img.dataset.retried = '1';
            img.src = canonical;
            return;
        }
        img.replaceWith(createReportAvatarFallback(img.dataset.initial || '?', img.dataset.sizeClass || ''));
    };

    window.createReportAvatarFallback = function(initial, sizeClass = '') {
        const span = document.createElement('span');
        span.className = `report-avatar${sizeClass ? ' ' + sizeClass : ''} fallback`;
        span.textContent = initial || '?';
        return span;
    };

    function renderPodiumCard(item, index) {
        const medals = ['🥇', '🥈', '🥉'];
        return `<div class="podium-card rank-${index + 1}"><div class="podium-medal">${medals[index] || '🏅'}</div>${renderAvatar(item.avatar, item.friend_name, item.user_id)}<strong>${escapeHtml(item.friend_name || '未知')}</strong><span>${fmt(item.message_count)} 条</span><small>发送 ${fmt(item.sent_count)} · 接收 ${fmt(item.received_count)}</small></div>`;
    }

    function platformBadges(value) {
        return String(value || '-').split('+').map(platform => {
            const name = platform.trim() || '-';
            const cls = name === 'wechat' || name === 'qq' ? name : 'unknown';
            return `<span class="platform-chip ${cls}">${name === 'wechat' ? '微信' : name === 'qq' ? 'QQ' : escapeHtml(name)}</span>`;
        }).join('');
    }

    function escapeAttr(value) { return escapeHtml(value).replace(/`/g, '&#96;'); }

    function renderAIAnalysis(ai = {}) {
        if (!ai || Object.keys(ai).length === 0) return '';
        const reason = ai.error || ai.pattern_analysis?.error;
        const text = ai.pattern_analysis?.partner_analysis || ai.summary;
        if (reason || text) return `<section class="report-section ai-block"><h4>AI 点评</h4>
            <p class="mb-0">${escapeHtml(reason ? '未能生成点评。' + reason : text)}</p></section>`;
        return `
            <section class="report-section ai-block">
                <h4>AI 分析</h4>
                ${scopeNote('AI 内容由大模型根据报告统计摘要与部分文本样本归纳生成，属于主观解读与建议，不是精确统计结果；其参考的数据范围与上方报告主口径一致。')}
                <div class="ai-grid">${aiItem('个人风格', ai.personal_style)}${aiItem('交流模式', ai.communication_patterns)}${aiItem('词汇分析', ai.vocabulary_analysis)}${aiItem('综合评价', ai.overall_evaluation)}</div>
            </section>
        `;
    }

    const PLATFORM_LABELS = { wechat: '微信', qq: 'QQ' };
    const MESSAGE_TYPE_LABELS = {
        text: '文本', image: '图片', voice: '语音', video: '视频', file: '文件', system: '系统消息',
        emoji: '表情', face: '表情', link: '链接', location: '位置', quote: '引用', reply: '引用回复',
        chatrecord: '聊天记录', record: '语音', hongbao: '红包', miniprogram: '小程序', live: '直播',
        appmsg: '应用消息', voip: '音视频通话', card: '名片', audio: '语音', forward: '转发记录',
        json: '卡片消息', other: '其他', unknown: '其他'
    };
    function platformLabelName(platform) { return PLATFORM_LABELS[platform] || platform || '未知'; }
    function messageTypeLabelName(type) { return MESSAGE_TYPE_LABELS[type] || type || '未知'; }

    // 合并语义相同的旧类型，避免图例出现重复中文名（record 为旧版语音、face 为表情、unknown 归入其他）
    function normalizeTypeDistribution(distribution) {
        const merged = {};
        Object.entries(distribution || {}).forEach(([type, value]) => {
            let key = type;
            if (key === 'record') key = 'voice';
            else if (key === 'face') key = 'emoji';
            else if (key === 'unknown') key = 'other';
            merged[key] = (merged[key] || 0) + Number(value || 0);
        });
        return merged;
    }

    function renderGroupHero(data) {
        const gi = data.group_info || {};
        const bs = data.basic_stats || {};
        const period = data.period || {};
        const isMergedGroup = Boolean(gi.is_merged);
        const mergedGroups = gi.merged_groups || [];
        const mergedCount = mergedGroups.length || Number(gi.merged_count || 0);
        const platformLabel = gi.platform === 'wechat' ? '微信群聊' : gi.platform === 'qq' ? 'QQ 群聊' : '群聊';
        const memberText = gi.member_count ? `${gi.member_count_estimated ? '约' : ''}${fmt(gi.member_count)} 名成员` : '成员数未知';
        const heroTitle = (isMergedGroup && mergedGroups.length)
            ? (mergedCount === 2 ? mergedGroups.map(g => g.name).join(' + ') : mergedGroups.map(g => g.name).join('、'))
            : (gi.name || '群聊');
        const ann = !isMergedGroup && gi.announcement ? `<div class="group-announcement"><i class="bi bi-megaphone me-1"></i>群公告：${escapeHtml(gi.announcement)}</div>` : '';
        const mergedChips = isMergedGroup && mergedGroups.length ? `
            <div class="group-merged-caption"><i class="bi bi-collection me-1"></i>合并的群聊（${fmt(mergedCount)} 个，并列统计、不分主副）</div>
            <div class="group-merged-chips">
                ${mergedGroups.map(g => `
                    <span class="group-merged-chip" title="${escapeAttr(g.name)}">
                        ${renderAvatar(g.avatar_url, g.name, g.user_id, 'sm')}
                        <span>${escapeHtml(g.name)} <b>${fmt(g.message_count)} 条</b> <small>${fmt(g.speaker_count)} 人发言</small></span>
                    </span>
                `).join('')}
            </div>` : '';
        return `
            <div class="report-hero report-hero-pro">
                <div class="report-hero-main">
                    <div class="report-kicker">${isMergedGroup ? `Merged Group Annual Insight · 群聊合并年度报告（${mergedCount} 个群）` : 'Group Annual Insight · 群聊年度报告'}</div>
                    <div class="group-hero-avatar-row">
                        ${renderAvatar(gi.avatar_url, gi.name, gi.user_id, 'lg')}
                        <div style="min-width:0">
                            <h3 class="group-hero-name mb-1${isMergedGroup ? ' is-merged' : ''}">${escapeHtml(heroTitle)}</h3>
                            <div class="group-hero-meta-line mb-0">
                                <span>${platformLabel}${isMergedGroup ? ` · 合并 ${fmt(mergedCount)} 个群` : ''}</span><span>·</span><span>${memberText}</span><span>·</span><span>期内 ${fmt(gi.active_speakers || bs.speaker_count)} 人发言</span>
                            </div>
                        </div>
                    </div>
                    <p>${escapeHtml(period.start_date || data.start_date || '')} 至 ${escapeHtml(period.end_date || data.end_date || '')}</p>
                    <div class="report-hero-tags">
                        <span>正常消息 ${fmt(bs.total_messages)} 条</span>
                        <span>聊天字数约 ${wanTextGroup(bs.total_words)}</span>
                        <span>活跃 ${fmt(bs.active_days)} 天</span>
                        ${gi.card_holder_count ? `<span>${fmt(gi.card_holder_count)} 人设有群名片</span>` : ''}
                        ${isMergedGroup ? `<span>${fmt(mergedCount)} 个群合并统计</span>` : ''}
                    </div>
                    ${mergedChips}
                    ${ann}
                    <div class="mt-3 d-flex gap-2 flex-wrap">
                        <button type="button" class="btn btn-sm btn-primary rounded-pill px-3" data-open-export="1"><i class="bi bi-image-fill me-1"></i>导出群年报图片 · 5 张长图</button>
                    </div>
                </div>
                <div class="report-hero-side">
                    <div class="report-meta">生成时间<br><strong>${formatDate(data.generated_at)}</strong></div>
                    <div class="report-hero-highlight">群内最热 ${Number(data.time_analysis?.summary?.busiest_hour ?? 20)} 时<br><strong>${fmt(data.time_analysis?.summary?.busiest_hour_count || 0)} 条</strong></div>
                </div>
            </div>`;
    }

    function wanTextGroup(n) {
        const v = Number(n || 0);
        if (v >= 10000) return `${(v / 10000).toFixed(1)} 万字`;
        return `${fmt(v)} 字`;
    }

    let currentGroupPlatform = 'wechat';
    function renderGroupRankCard(title, subtitle, rows, unitText, scope) {
        const lim = reportRankLimit || 20;
        return `
            <div class="rank-board-card">
                <div class="rank-board-head"><div><h5>${escapeHtml(title)}</h5><p>${escapeHtml(subtitle)}</p>${scopeNote(scope || '', 'insight-scope-note')}</div></div>
                <div class="rank-board-list compact">
                    ${rows && rows.length ? rows.slice(0, lim).map((item, index) => `
                        <div class="rank-board-row ${index < 3 ? 'top' : ''}">
                            <span class="rank-pill">${index + 1}</span>
                            <div class="group-rank-member">
                                ${renderAvatar(item.avatar, item.name, '', 'sm')}
                                <div class="group-rank-name-box">
                                    <strong title="${escapeAttr(item.name)}">${escapeHtml(item.name)}</strong>
                                    <small>${item.wechat_name ? `${currentGroupPlatform === 'qq' ? 'QQ昵称：' : '微信昵称：'}${escapeHtml(item.wechat_name)}` : escapeHtml(item.name_source === '群昵称' ? '群昵称' : (item.name_source || ''))}</small>
                                </div>
                            </div>
                            <div style="text-align:right;flex:0 0 auto">
                                <strong>${fmt(item.value)}</strong> <small class="text-muted">${escapeHtml(unitText || item.extra_label || '')}</small>
                            </div>
                        </div>
                    `).join('') : '<div class="empty-mini">暂无数据</div>'}
                </div>
            </div>`;
    }

    function renderGroupCalendarHtml(dailyMap) {
        const entries = Object.entries(dailyMap || {});
        if (!entries.length) return '';
        const counts = entries.map(([, v]) => Number(v) || 0);
        const maxVal = Math.max(...counts, 1);
        const byMonth = {};
        entries.forEach(([ds, c]) => {
            const m = ds.slice(0, 7);
            if (!byMonth[m]) byMonth[m] = {};
            byMonth[m][Number(ds.slice(8, 10))] = Number(c) || 0;
        });
        const months = Object.keys(byMonth).sort();
        const wdLabels = ['一', '二', '三', '四', '五', '六', '日'];
        return `
            <div class="group-cal-wrap">
                <div class="group-cal-months">
                    ${months.map(m => {
                        const [y, mon] = m.split('-').map(Number);
                        const daysInMonth = new Date(y, mon, 0).getDate();
                        const firstDow = (new Date(y, mon - 1, 1).getDay() + 6) % 7;
                        let cells = '';
                        for (let i = 0; i < firstDow; i++) cells += '<div class="group-cal-cell empty"></div>';
                        for (let d = 1; d <= daysInMonth; d++) {
                            const val = byMonth[m][d] || 0;
                            const ds = `${m}-${String(d).padStart(2, '0')}`;
                            if (!val) {
                                cells += `<div class="group-cal-cell" title="${ds}：无消息"></div>`;
                            } else {
                                const alpha = 0.16 + 0.78 * Math.pow(val / maxVal, 0.5);
                                const txtColor = alpha > 0.48 ? '#fff' : 'var(--text, #1e293b)';
                                cells += `<div class="group-cal-cell has-data" style="background:rgba(79,70,229,${alpha.toFixed(2)});color:${txtColor}" title="${ds}：${fmt(val)} 条消息">${d}</div>`;
                            }
                        }
                        return `<div class="group-cal-month"><h6>${y} 年 ${mon} 月</h6><div class="group-cal-weekdays">${wdLabels.map(w => `<span>${w}</span>`).join('')}</div><div class="group-cal-grid">${cells}</div></div>`;
                    }).join('')}
                </div>
            </div>`;
    }

    function renderGroupReportBody(data) {
        const gi = data.group_info || {};
        const bs = data.basic_stats || {};
        const ta = data.time_analysis || {};
        const summary = ta.summary || {};
        const mr = data.member_rankings || {};
        const hl = data.highlights || {};
        const mvp = data.monthly_mvp || [];
        const silentRows = data.silent_members_preview || [];
        const isMergedGroup = Boolean(gi.is_merged);
        const mergedGroups = gi.merged_groups || [];
        const mergedCount = mergedGroups.length || Number(gi.merged_count || 0);
        const scopeMsgs = isMergedGroup
            ? `由 ${mergedCount} 个群合并统计（当作一个虚拟群）：统计该时间段内这些群的全部正常聊天消息（不含系统提示 ${fmt(bs.system_count)} 条；不套用 80 人小群规则）`
            : `仅「${gi.name || '本群'}」在该时间段内的正常聊天消息（不含系统提示 ${fmt(bs.system_count)} 条；不套用 80 人小群规则）`;
        const scopeWords = '字数仅统计文本(text)/引用回复(reply,quote)/转发(forward)字符（含标点与字母数字），图片/表情/语音等计 0';

        currentGroupPlatform = gi.platform || 'wechat';
        const rankScopeName = gi.platform === 'qq'
            ? '名字优先取 QQ 群名片/群昵称，未设群名片取 QQ 原昵称（绝不用好友备注）；本人也显示其群内昵称，副行标注 QQ 原昵称。'
            : '名字优先取当前群名片（群昵称）；未设群名片直接用微信原昵称（未备注即原昵称，不用备注改动）；本人显示群内昵称。';

        return `
            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">🏆</span><div><h4>全群核心数据</h4><p>一个群的热闹程度与发言生态</p>${scopeNote(scopeMsgs, 'mt-1 mb-0')}</div></div>
                <div class="report-stat-grid enhanced">
                    ${statCard('群内总消息', fmt(bs.total_messages), `${scopeMsgs}；另含系统提示 ${fmt(bs.system_count)} 条`, '💬')}
                    ${statCard('全群聊天字数', wanTextGroup(bs.total_words), `${scopeWords}`, '🔤')}
                    ${statCard('发言群友数', fmt(bs.speaker_count), '期内至少发过 1 条非系统消息的去重人数', '👥')}
                    ${statCard('活跃天数', `${fmt(bs.active_days)} / ${fmt(bs.range_days)} 天`, `有消息日期占比 ${bs.active_day_ratio}%`, '📅')}
                    ${statCard('活跃日均消息', fmt(bs.avg_per_day), '总消息 ÷ 有发言天数（按自然日约 ' + fmt(bs.avg_per_calendar_day) + ' 条）', '📈')}
                    ${statCard('深夜发言占比', `${bs.night_ratio_pct}%`, `23:00–06:00 消息 ${fmt(bs.night_count)} 条 ÷ 总消息`, '🌙')}
                    ${statCard('图片与表情包占比', `${bs.sticker_ratio_pct}%`, `图片 ${fmt(bs.image_count)} 条 + 表情 ${fmt(bs.emoji_count)} 条`, '🖼️')}
                    ${statCard('Top10 发言集中度', `${bs.top10_share}%`, `前10名群友占全群消息比例（第1名 ${bs.top1_share}%、前5名 ${bs.top5_share}%）`, '🎯')}
                </div>
            </section>

            ${isMergedGroup && mergedGroups.length ? `
            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">🧩</span><div><h4>合并群聊构成</h4><p>${fmt(mergedCount)} 个群各自贡献了多少热度</p>${scopeNote('按所选各群在报告区间内的正常消息条数汇总（仅按消息量降序展示各群贡献，不分主副群）；占比分母为合并后的正常消息总数（不含系统提示）；同一微信/QQ 好友跨群按同一人合并统计。', 'mt-1 mb-0')}</div></div>
                <div class="group-merged-grid">
                    ${mergedGroups.map((g, idx) => `
                        <div class="group-merged-card">
                            ${renderAvatar(g.avatar_url, g.name, g.user_id, 'sm')}
                            <div class="gm-info">
                                <div class="gm-name" title="${escapeAttr(g.name)}">${escapeHtml(g.name)}</div>
                                <div class="gm-meta">${fmt(g.message_count)} 条 · ${fmt(g.speaker_count)} 人发言 · 活跃 ${fmt(g.active_days)} 天${g.member_count ? ` · ${g.member_count_estimated ? '约 ' : ''}${fmt(g.member_count)} 人` : ''}</div>
                                <div class="gm-share"><i style="width:${Math.max(0, Math.min(100, Number(g.share_pct) || 0))}%"></i></div>
                            </div>
                            <div class="gm-val"><strong>${escapeHtml(String(g.share_pct ?? 0))}%</strong><small>${wanTextGroup(g.words)}</small></div>
                        </div>
                    `).join('')}
                </div>
            </section>` : ''}

            <section class="report-section">
                <div class="section-title"><span class="section-icon">🎖️</span><div><h4>群友荣耀榜 · 群昵称优先</h4><p>七种视角看看群里都是谁在发光发热</p>${scopeNote(rankScopeName, 'mt-1 mb-0')}</div></div>
                <div class="group-rank-grid">
                    ${renderGroupRankCard('发言条数王', '按正常聊天消息条数排行（不含系统提示）', mr.by_messages, '条', `仅${isMergedGroup ? `合并的 ${mergedCount} 个群` : `「${gi.name}」`}期内条数；不含图片/文字类型限制。${rankScopeName}`)}
                    ${renderGroupRankCard('码字字数王', '谁写的字最多（含标点字符）', mr.by_words, '字', `${scopeWords}。${rankScopeName}`)}
                    ${renderGroupRankCard('全勤签到王', '发言天数最多的群友', mr.by_active_days, '天', `统计期内有非系统发言的自然日数（最多 ${fmt(bs.active_days)} 天）。${rankScopeName}`)}
                    ${renderGroupRankCard('深夜守夜人', '23:00–06:00 发言最多', mr.by_night, '条', '按消息本地时间 23:00–05:59 共 7 个小时汇总条数。' + rankScopeName)}
                    ${renderGroupRankCard('早起卷王', '06:00–09:00 发言最多', mr.by_morning, '条', '按消息本地时间 06:00–08:59 共 3 个小时汇总条数。' + rankScopeName)}
                    ${renderGroupRankCard('连发机关枪', '单人最长连续发言条数', mr.by_burst, '连发', '同一人相邻两条发言间隔 ≤10 分钟视为连续，统计个人最大连发条数。' + rankScopeName)}
                    ${renderGroupRankCard('斗图达人', '图片 + 表情包合计最多', mr.sticker_top, '张', '按 message_type 为 image 与 emoji/face 的消息合计条数（不含文件/链接卡片）。' + rankScopeName)}
                </div>
            </section>

            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">👑</span><div><h4>每月话事人</h4><p>每个月谁撑起了这个群的话题</p>${scopeNote('取每个自然月内发言条数最多的群友（若某月仅 1 人发言也照常列出）；占比分母为该月全群正常消息数。', 'mt-1 mb-0')}</div></div>
                <div class="group-mvp-grid">
                    ${mvp.length ? mvp.map(m => `
                        <div class="group-mvp-card">
                            ${renderAvatar(m.avatar, m.name, '', 'sm')}
                            <div style="min-width:0">
                                <div class="group-mvp-month">${escapeHtml(m.label)}话事人</div>
                                <div class="group-mvp-name" title="${escapeAttr(m.name)}">${escapeHtml(m.name)}</div>
                                <div class="group-mvp-meta">${fmt(m.count)} 条 · 占当月 ${m.share_pct}%</div>
                            </div>
                        </div>
                    `).join('') : '<div class="empty-mini">暂无月度数据</div>'}
                </div>
            </section>

            <section class="report-section">
                <div class="section-title"><span class="section-icon">⏰</span><div><h4>群聊时间节奏</h4><p>24 小时、星期、月度与消息类型</p>${scopeNote(scopeMsgs, 'mt-1 mb-0')}</div></div>
                <div class="report-chart-grid">
                    <div class="report-chart-card"><h5>全群 24 小时分布</h5>${scopeNote('全群正常消息按小时汇总（0–23 点）', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="groupHourlyChart"></canvas></div></div>
                    <div class="report-chart-card"><h5>全群星期分布</h5>${scopeNote('全群正常消息按周一到周日汇总', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="groupWeekdayChart"></canvas></div></div>
                    <div class="report-chart-card"><h5>消息类型分布</h5>${scopeNote('正常消息按类型归并统计（引用合并、未命名类型归入其他）', 'chart-scope-inline')}<div class="report-canvas-wrap"><canvas id="groupTypeChart"></canvas></div></div>
                </div>
                <div class="report-chart-card mt-3"><h5>逐月消息趋势</h5>${scopeNote('柱状为该月正常消息条数（跨月日期范围按自然月切分）', 'chart-scope-inline')}<div class="report-canvas-wrap" style="height:300px"><canvas id="groupMonthlyChart"></canvas></div></div>
            </section>

            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">🗓️</span><div><h4>全群聊天热力日历</h4><p>颜色越深，当天消息越多<span class="screen-hint">。将鼠标停在色块上可查看条数。</span></p>${scopeNote(`${scopeMsgs}，按本地日期汇总。`, 'mt-1 mb-0')}</div></div>
                ${renderGroupCalendarHtml(ta.daily_distribution || {})}
            </section>

            <section class="report-section">
                <div class="section-title"><span class="section-icon">✨</span><div><h4>高光时刻</h4><p>最沸腾的几天、最密集的时段与最长连聊</p>${scopeNote('均基于本群正常消息统计；最长单条消息只展示前 80 字预览，避免断章取义。', 'mt-1 mb-0')}</div></div>
                <div class="group-highlight-grid">
                    <div class="group-highlight-card">
                        <h6>🔥 单日消息量 Top 5</h6>
                        ${(hl.peak_days || []).map((d, i) => `<div class="d-flex justify-content-between py-1 border-bottom"><span>${i + 1}. ${escapeHtml(d.date)}</span><strong>${fmt(d.count)} 条</strong></div>`).join('') || '暂无'}
                    </div>
                    <div class="group-highlight-card">
                        <h6>🕐 全天最热闹的小时 Top 5</h6>
                        ${(hl.peak_hours || []).map(p => `<span class="badge text-bg-primary me-1 mb-1 p-2">${escapeHtml(p.label)} · ${fmt(p.count)}条</span>`).join('')}
                        <div class="mt-2 small text-muted">最密集小时占总消息约 ${fmt((hl.peak_hours && hl.peak_hours[0]?.share_pct) || 0)}%</div>
                    </div>
                    <div class="group-highlight-card">
                        <h6>🔄 最长连续有消息天数</h6>
                        <strong>${fmt(hl.longest_streak?.days || 0)} 天</strong>
                        <div class="small text-muted mt-1">${escapeHtml(hl.longest_streak?.start || '')} 至 ${escapeHtml(hl.longest_streak?.end || '')}</div>
                        <div class="small text-muted mt-2">单日峰值：${escapeHtml(summary.busiest_day || '-')}（${fmt(summary.busiest_day_count || 0)} 条）</div>
                    </div>
                    <div class="group-highlight-card">
                        <h6>📜 全群最长的一条文字</h6>
                        <strong>${fmt(hl.longest_text?.length || 0)} 字</strong>
                        <div class="small text-muted mt-1">${escapeHtml(hl.longest_text?.name || '')} · ${escapeHtml(hl.longest_text?.date || '')}</div>
                        <p class="small mt-2 mb-0 text-break" style="line-height:1.6">${escapeHtml(hl.longest_text?.snippet || '')}${(hl.longest_text?.snippet || '').length >= 80 ? '…' : ''}</p>
                    </div>
                </div>
            </section>

            <section class="report-section glass-section">
                <div class="section-title"><span class="section-icon">☁️</span><div><h4>群聊词云</h4><p>群里大家最爱聊什么</p>${scopeNote('词云仅抽取文本(text)/引用回复(reply)/引用(quote)清洗后的分词（去链接/占位符/停用词，超约100万字符均匀抽样）。', 'mt-1 mb-0')}</div></div>
                <div class="row g-3">
                    <div class="col-12">${renderWordCloud('全群高频词云', data.vocabulary?.keywords || [], { group: 'all', scope: '本群全部成员文本/引用回复，清洗分词后的频率' })}</div>
                </div>
            </section>

            ${gi.has_snapshot && silentRows.length ? `
            <section class="report-section">
                <div class="section-title"><span class="section-icon">🫧</span><div><h4>潜水围观团 · ${fmt(data.silent_count || 0)} 人</h4><p>在群里潜水未冒泡的小伙伴（随机展示 30 位）</p>${scopeNote(data.caliber_notes?.silent || '名单来自当前群成员快照与期内发言差集，仅供娱乐。', 'mt-1 mb-0')}</div></div>
                <div class="group-lurker-wall">
                    ${silentRows.map(s => `
                        <div class="group-lurker-item" title="${escapeAttr(s.name)}">
                            ${renderAvatar(s.avatar, s.name, '', 'sm')}
                            <span>${escapeHtml(s.name)}</span>
                        </div>
                    `).join('')}
                </div>
            </section>` : ''}
        `;
    }

    function drawGroupReportCharts(data) {
        if (!window.Chart) return;
        renderedCharts.forEach(chart => chart.destroy());
        renderedCharts = [];
        const ta = data.time_analysis || {};
        const hourly = Array.isArray(ta.hourly_distribution) ? ta.hourly_distribution : [];
        const weekdays = Array.isArray(ta.weekday_distribution) ? ta.weekday_distribution : [];
        const monthly = Array.isArray(ta.monthly_distribution) ? ta.monthly_distribution : [];
        drawBar('groupHourlyChart', hourly.map((_, i) => `${i}时`), hourly, '#4f46e5');
        drawBar('groupWeekdayChart', ['周一', '周二', '周三', '周四', '周五', '周六', '周日'], weekdays.slice(0, 7), '#0ea5e9');
        drawBar('groupMonthlyChart', monthly.map(m => m.month), monthly.map(m => m.messages), '#10b981');
        const groupPie = window.ReportExporter?.buildPieEntries ? window.ReportExporter.buildPieEntries(data.basic_stats?.type_distribution || {}, 10) : [];
        if (groupPie.length) drawPie('groupTypeChart', groupPie, null, null);
        else drawPie('groupTypeChart', data.basic_stats?.type_distribution || {}, ['#b44e32', '#2f5d50', '#c4892b', '#4b6b88', '#7d5a6f'], messageTypeLabelName);
    }

    function drawReportCharts(data, isDuo = false) {
        if (!window.Chart) return;
        renderedCharts.forEach(chart => chart.destroy());
        renderedCharts = [];
        if (isDuo) {
            const td = data.time_distribution || {};
            const hourly = Array.isArray(td.hourly_distribution) ? td.hourly_distribution : [];
            const weekdays = Array.isArray(td.weekday_distribution) ? td.weekday_distribution : [];
            drawBar('duoHourlyChart', hourly.map((_, i) => `${i}时`), hourly.map(v => v || 0), '#6366f1');
            drawBar('duoWeekdayChart', ['周一', '周二', '周三', '周四', '周五', '周六', '周日'].slice(0, weekdays.length || 7), (weekdays.length ? weekdays : [0,0,0,0,0,0,0]).map(v => v || 0), '#0ea5e9');
            return;
        }
        const stats = data.basic_stats || {};
        const time = data.time_analysis || {};
        drawPie('reportPlatformChart', stats.platform_distribution || {}, ['#22c55e', '#38bdf8', '#6366f1'], platformLabelName);
        const personalPie = window.ReportExporter?.buildPieEntries ? window.ReportExporter.buildPieEntries(stats.type_distribution || {}, 10) : [];
        if (personalPie.length) drawPie('reportTypeChart', personalPie, null, null);
        else drawPie('reportTypeChart', normalizeTypeDistribution(stats.type_distribution || {}), ['#b44e32', '#2f5d50', '#c4892b', '#4b6b88', '#7d5a6f'], messageTypeLabelName);
        drawBar('reportHourlyChart', (time.hourly_distribution || []).map(x => `${x.hour}时`), (time.hourly_distribution || []).map(x => x.count), '#4f46e5');
        drawLine('reportMonthlyChart', (time.monthly_distribution || []).map(x => x.month), (time.monthly_distribution || []).map(x => x.count), '#10b981');
        const waterHr = data.group_analysis?.hourly_my_distribution || [];
        if (waterHr.length) drawBar('groupWaterHourlyChart', waterHr.map(x => `${x.hour}时`), waterHr.map(x => x.count), '#0ea5e9');
    }

    function drawPie(id, objectData, colors, labelFn) {
        const el = document.getElementById(id);
        if (!el) return;
        const isEntryArr = Array.isArray(objectData) && objectData.length && typeof objectData[0] === 'object';
        const labels = isEntryArr ? objectData.map(e => e.label) : Object.entries(objectData || {}).filter(([, v]) => Number(v) > 0).map(([k]) => (labelFn ? labelFn(k) : (k || '未知')));
        const values = isEntryArr ? objectData.map(e => e.value) : Object.entries(objectData || {}).filter(([, v]) => Number(v) > 0).map(([, v]) => v);
        const bg = isEntryArr ? objectData.map(e => e.color) : colors;
        renderedCharts.push(new Chart(el, {
            type: 'doughnut',
            data: { labels: labels.length ? labels : ['暂无数据'], datasets: [{ data: values.length ? values : [1], backgroundColor: bg }] },
            options: { ...chartOptions(), cutout: '62%' }
        }));
    }

    function drawBar(id, labels, values, color) {
        const el = document.getElementById(id);
        if (!el) return;
        renderedCharts.push(new Chart(el, { type: 'bar', data: { labels, datasets: [{ label: '消息数', data: values, backgroundColor: color }] }, options: chartOptions(true) }));
    }

    function drawLine(id, labels, values, color) {
        const el = document.getElementById(id);
        if (!el) return;
        renderedCharts.push(new Chart(el, { type: 'line', data: { labels, datasets: [{ label: '消息数', data: values, borderColor: color, backgroundColor: 'rgba(16,185,129,.14)', fill: true, tension: .35 }] }, options: chartOptions(true) }));
    }

    function chartOptions(withAxis = false) {
        return { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } }, scales: withAxis ? { y: { beginAtZero: true } } : undefined };
    }

    function statCard(label, value, unit, icon = '✨') { return `<div class="report-stat"><div class="report-stat-icon">${icon}</div><span>${label}</span><strong>${value}</strong><small>${unit}</small></div>`; }
    function aiItem(title, value) { return `<div class="ai-item"><strong>${title}</strong><p>${escapeHtml(value || '未生成')}</p></div>`; }
    function fmt(value) { return Number(value || 0).toLocaleString('zh-CN'); }
    function formatDate(value) { if (!value) return '-'; const date = new Date(value); return Number.isNaN(date.getTime()) ? escapeHtml(value) : date.toLocaleString('zh-CN'); }
    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, function(c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function init() {
        if (window.__REPORT_CENTER_INITIALIZED__) return;
        window.__REPORT_CENTER_INITIALIZED__ = true;
        document.addEventListener('click', (event) => {
            const calendarDay = event.target.closest('.calendar-cell[data-calendar-date]');
            if (calendarDay) {
                showCalendarDayDetail(calendarDay.dataset.calendarDate || '');
                return;
            }
            if (event.target.closest('[data-open-export-water]')) {
                if (window.ReportExporter?.openWater) window.ReportExporter.openWater();
                else if (window.ReportExporter) window.ReportExporter.open();
                return;
            }
            if (event.target.closest('[data-group-long-poster]')) {
                if (window.ReportExporter?.openLongPoster) window.ReportExporter.openLongPoster();
                else if (window.ReportExporter) window.ReportExporter.open();
                return;
            }
            if (event.target.closest('[data-open-export]')) {
                if (window.ReportExporter) window.ReportExporter.open();
                return;
            }
            if (event.target.closest('[data-calendar-random]')) {
                pickRandomCalendarDay();
                return;
            }
            if (event.target.closest('[data-calendar-close]')) {
                resetCalendarDetail();
                return;
            }
            const chipRemove = event.target.closest('[data-group-chip-remove]');
            if (chipRemove) {
                groupSelectedIds.delete(String(chipRemove.dataset.groupChipRemove || ''));
                syncGroupSelectUI();
                return;
            }
            const token = event.target.closest('.word-token[data-word]');
            if (token) openWordSentences(token.dataset.word || '', token.dataset.wordGroup || 'all', token.dataset.cloudTitle || '');
        });
        document.addEventListener('keydown', (event) => {
            const modal = document.getElementById('wordSentencesModal');
            if (event.key === 'Escape' && modal && !modal.hidden) {
                closeWordSentencesModal();
                return;
            }
            const token = event.target.closest?.('.word-token[data-word]');
            if (token && (event.key === 'Enter' || event.key === ' ')) {
                event.preventDefault();
                openWordSentences(token.dataset.word || '', token.dataset.wordGroup || 'all', token.dataset.cloudTitle || '');
            }
        });
        if ($('#reportViewContent')) {
            loadReportView();
            return;
        }
        setDefaultDates();
        loadHistoryReports().catch(error => toast(error.message, 'error'));
        $('#generateReportBtn')?.addEventListener('click', generateReport);
        $('#refreshHistoryBtn')?.addEventListener('click', () => loadHistoryReports().catch(error => toast(error.message, 'error')));
        $('#historyTypeFilter')?.addEventListener('change', () => loadHistoryReports().catch(error => toast(error.message, 'error')));
        $('#reportType')?.addEventListener('change', (event) => {
            syncReportTypeUI(event.target.value);
        });
        $('#groupSearchInput')?.addEventListener('input', renderGroupOptions);
        const groupSelectEl = $('#groupSelect');
        if (groupSelectEl) {
            // 单击选项直接切换多选，不要求按住 Ctrl/⌘
            groupSelectEl.addEventListener('mousedown', (event) => {
                const opt = event.target.closest('option');
                if (!opt) return;
                event.preventDefault();
                const val = String(opt.value || '');
                if (!val) return;
                if (groupSelectedIds.has(val)) groupSelectedIds.delete(val);
                else groupSelectedIds.add(val);
                syncGroupSelectUI();
                groupSelectEl.focus();
            });
            // 键盘操作（方向键 + 空格/Ctrl+方向）保持与原生多选同步
            groupSelectEl.addEventListener('change', () => {
                const next = Array.from(groupSelectEl.selectedOptions || [])
                    .map(o => String(o.value || '')).filter(Boolean);
                groupSelectedIds.clear();
                next.forEach(v => groupSelectedIds.add(v));
                syncGroupSelectUI();
            });
        }
        $('#clearGroupBtn')?.addEventListener('click', () => {
            groupSelectedIds.clear();
            syncGroupSelectUI();
        });
        $('#reloadGroupBtn')?.addEventListener('click', () => {
            loadGroupCandidates(true).catch(error => toast(error.message, 'error'));
        });
        syncReportTypeUI($('#reportType')?.value);
    }

    window.ReportCenterApp = { init };
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
