/*
 * 群聊年度报告 · 图片导出模块（第三个报告类型专用）
 * 由 report_export.js 注入绘图工具包后调用：
 *   window.ReportGroupExport.create(TOOLKIT)
 * 特点：
 *  - 所有群友名称一律使用后端已按「群昵称 > 历史群内显示名 > 微信/QQ昵称」解析好的 item.name；
 *  - 默认真实头像、真实群昵称（隐私模式选 initial / mask 时降级为首字色块或脱敏代号）；
 *  - 每张卡片页脚小字标注统计口径；长图原生一次性绘制（非网页截图），适合直接发回微信群。
 */
(function () {
    const AVATAR_COLORS = ['#6366f1', '#8b5cf6', '#ec4899', '#f59e0b', '#10b981', '#0ea5e9', '#14b8a6', '#f43f5e'];

    function create(TK) {
        const {
            fmt, wanText, shortAxis, text, textWidth, setFont, fitText, rr, fillBox, pill,
            progressBar, drawBackground, drawFooter, drawStandardHeader, drawAvatarCircle,
            drawLineArea, drawBarsVertical, layoutWordCloud, hexAlpha
        } = TK;

        function hashColor(str) {
            const s = String(str || '?');
            let h = 0;
            for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
            return AVATAR_COLORS[h % AVATAR_COLORS.length];
        }

        function shortGroupName(data, maxChars = 14) {
            const name = String(data.group_info?.name || '群聊').trim();
            return name.length > maxChars ? name.slice(0, maxChars - 1) + '…' : name;
        }

        // 合并报告涉及的群聊名清单（按来源列表顺序，并列统计、不分主副）
        function mergedGroupNames(data) {
            const gi = data?.group_info || {};
            const names = (gi.merged_groups || []).map(g => String(g?.name || '').trim()).filter(Boolean);
            if (names.length) return names;
            if (gi.is_merged) {
                return String(gi.name || '').split(/\s*[+、]\s*/).map(s => s.trim()).filter(Boolean);
            }
            return [];
        }

        function mergedGroupCount(data) {
            const gi = data?.group_info || {};
            return (gi.merged_groups || []).length || Number(gi.merged_count || 0) || (gi.is_merged ? mergedGroupNames(data).length : 0);
        }

        // 9 图卡片头部简称：合并报告明确标注「合并 N 群」，单群取群名简称
        function groupCardTag(data, maxChars = 6) {
            if (data?.group_info?.is_merged) return `合并 ${mergedGroupCount(data)} 群`;
            return shortGroupName(data, maxChars);
        }

        // 导出页脚/署名：合并报告并列列出全部群聊名，不加「等」；字号由调用方自适应
        function groupFootName(data, maxChars = 9999) {
            const gi = data?.group_info || {};
            if (gi.is_merged) {
                const names = mergedGroupNames(data);
                if (names.length) {
                    const joined = names.join('、');
                    return joined.length > maxChars ? `${joined.slice(0, Math.max(1, maxChars - 1))}…` : joined;
                }
            }
            return shortGroupName(data, maxChars);
        }

        // 合并报告的展示名：完整并列列出所有群聊名（2 个用 A + B，其余用「、」连接），不加「等」、不分主副
        function groupDisplayName(data) {
            const gi = data?.group_info || {};
            if (gi.is_merged) {
                const names = mergedGroupNames(data);
                if (names.length === 2) return `${names[0]} + ${names[1]}`;
                if (names.length > 2) return names.join('、');
            }
            return String(gi.name || '群聊');
        }

        function isGroupData(data) {
            return Boolean(data && (data.report_type === 'group' || (data.group_info && data.member_rankings)));
        }

        // 统一群友条目 -> 绘图人物对象（尊重隐私设置；名字默认已经是群昵称优先）
        function personFor(item, meta, idx = 0) {
            const rawName = String(item?.name || '群友').trim() || '群友';
            const color = hashColor(rawName + idx);
            if (meta.privacy === 'mask') {
                const code = String.fromCharCode(65 + (idx % 26)) + (idx >= 26 ? String(Math.floor(idx / 26)) : '');
                return { name: `群友${code}`, avatarChar: code.slice(0, 1), avatar: '', color, masked: true };
            }
            if (meta.privacy === 'initial') {
                return { name: rawName, avatarChar: rawName.slice(0, 1), avatar: '', color, masked: false };
            }
            return { name: rawName, avatarChar: rawName.slice(0, 1), avatar: item?.avatar || '', color, masked: false };
        }

        function collectPosterUrls(data, meta) {
            const urls = new Set();
            if (meta.privacy !== 'real') return [];
            const add = (u) => { if (u) urls.add(u); };
            add(data.group_info?.avatar_url);
            const mr = data.member_rankings || {};
            Object.values(mr).forEach(list => (list || []).forEach(r => add(r.avatar)));
            (data.monthly_mvp || []).forEach(m => add(m.avatar));
            (data.silent_members_preview || []).forEach(s => add(s.avatar));
            add(data.highlights?.longest_text?.avatar);
            return Array.from(urls).slice(0, 600);
        }

        function wrapTextLines(ctx, str, maxWidth, size, weight = 400) {
            setFont(ctx, size, weight, false);
            const out = [];
            let line = '';
            for (const ch of String(str || '')) {
                if (ch === '\n') { if (line) out.push(line); line = ''; continue; }
                const test = line + ch;
                if (ctx.measureText(test).width > maxWidth && line) {
                    out.push(line);
                    line = ch.trimStart();
                } else {
                    line = test;
                }
            }
            if (line) out.push(line);
            return out;
        }

        function tagPill(ctx, T, label, x, y) {
            return pill(ctx, label, x, y, { bg: T.soft, color: T.accent, dot: T.accentStrong, size: 19, h: 38 });
        }

        function drawFooterLocal(ctx, T, meta, H, def) {
            drawFooter(ctx, T, 1080, H, meta, meta.cardNo || 1);
        }

        // ---------------- 热力日历（GitHub 风格 7 行周列网格） ----------------
        function drawHeatmapGrid(ctx, T, dailyMap, box, meta) {
            const { x, y, w } = box;
            const start = new Date(meta.start.getTime());
            // 对齐到周一
            const dow = (start.getDay() + 6) % 7;
            start.setDate(start.getDate() - dow);
            const end = new Date(meta.end.getTime());
            const totalDays = Math.min(400, Math.max(1, Math.round((end - start) / 86400000) + 1));
            const weeks = Math.ceil(totalDays / 7);
            const gap = 4;
            const cell = Math.max(8, Math.min(22, Math.floor((w - (weeks - 1) * gap) / weeks)));
            const gridW = weeks * cell + (weeks - 1) * gap;
            const gridH = 7 * cell + 6 * gap;
            const vals = Object.values(dailyMap || {}).map(v => Number(v) || 0);
            const maxV = Math.max(...vals, 1);
            const wdLabels = ['一', '', '三', '', '五', '', '日'];
            wdLabels.forEach((lbl, r) => {
                if (lbl) text(ctx, lbl, x - 12, y + r * (cell + gap) + cell / 2, { size: 14, color: T.muted, align: 'right', baseline: 'middle' });
            });
            const monthMarks = [];
            let lastMonth = -1;
            for (let c = 0; c < weeks; c++) {
                for (let r = 0; r < 7; r++) {
                    const idx = c * 7 + r;
                    const d = new Date(start.getTime() + idx * 86400000);
                    if (d > end) continue;
                    if (d.getDate() === 1 || (c === 0 && r === dow && lastMonth === -1)) {
                        if (d.getMonth() + 1 !== lastMonth) {
                            monthMarks.push({ c, label: `${d.getMonth() + 1}月` });
                            lastMonth = d.getMonth() + 1;
                        }
                    }
                    const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
                    const v = Number(dailyMap?.[iso] || 0);
                    const cx = x + c * (cell + gap);
                    const cy = y + r * (cell + gap);
                    let color = T.soft || 'rgba(99,102,241,.08)';
                    if (v > 0) {
                        const ratio = Math.pow(v / maxV, 0.5);
                        color = ratio > 0.75 ? T.accentStrong : hexAlpha(T.accentStrong, 0.2 + ratio * 0.65);
                    }
                    fillBox(ctx, cx, cy, cell, cell, Math.max(2, cell * 0.22), color, null, false);
                }
            }
            monthMarks.forEach(m => {
                text(ctx, m.label, x + m.c * (cell + gap), y - 12, { size: 15, weight: 700, color: T.muted });
            });
            return y + gridH + 6;
        }

        // 模块内保存当前 images（renderCard 同步绘制时注入）
        let images = new Map();

        // ==================== 卡片绘制器 ====================
        const CARD_DRAW = {
            gCover(ctx, T, meta, data, H) {
                drawBackground(ctx, T, 1080, H, 31);
                const gi = data.group_info || {};
                const bs = data.basic_stats || {};
                const ms = data.my_stats || {};
                // 顶部胶囊与页码
                pill(ctx, (data.group_info?.is_merged) ? 'MERGED GROUP REPORT' : 'GROUP ANNUAL REPORT', 64, 56, { bg: T.soft, color: T.accent, dot: T.accentStrong, size: 20, h: 40 });
                text(ctx, meta.yearLabel, 1080 - 64, 76, { size: 24, weight: 700, color: T.muted, align: 'right', baseline: 'middle', numeric: true });

                // 群头像与群名
                const avatarY = H > 1200 ? 290 : 268;
                const groupAvUrl = meta.privacy === 'mask' ? '' : (gi.avatar_url || '');
                drawAvatarCircle(ctx, { name: gi.name, avatar: groupAvUrl, avatarChar: (gi.name || '群').slice(0, 1), color: T.accentStrong }, 1080 / 2, avatarY, 82, images, T, T.card);

                const isMergedGroup = Boolean(gi.is_merged);
                const mergedCount = mergedGroupCount(data);
                const tagLabel = `${gi.platform === 'qq' ? 'QQ 群聊' : '微信群聊'}${isMergedGroup ? `合并（${mergedCount} 个群）` : ''}年度报告`;
                text(ctx, tagLabel, 1080 / 2, avatarY + 124, { size: 23, weight: 700, color: T.accent, align: 'center', baseline: 'middle' });
                if (isMergedGroup) {
                    const srcNames = mergedGroupNames(data).join('、');
                    text(ctx, '群聊合并年度报告', 1080 / 2, avatarY + 190, { size: 56, weight: 800, color: T.title, align: 'center', baseline: 'middle', maxWidth: 940 });
                    text(ctx, `${meta.rangeLabel} · 期内 ${fmt(gi.active_speakers)} 人冒泡 · ${mergedCount} 个群并列统计`, 1080 / 2, avatarY + 236, { size: 20, color: T.sub, align: 'center', baseline: 'middle', maxWidth: 940 });
                    const coverList = `合并群聊（不分主副）：${srcNames}`;
                    let coverListSize = 16;
                    while (coverListSize > 10 && textWidth(ctx, coverList, coverListSize, 600) > 940) coverListSize -= 0.5;
                    text(ctx, coverList, 1080 / 2, avatarY + 266, { size: coverListSize, weight: 600, color: T.accent, align: 'center', baseline: 'middle', maxWidth: 940 });
                } else {
                    text(ctx, groupDisplayName(data), 1080 / 2, avatarY + 196, { size: 62, weight: 800, color: T.title, align: 'center', baseline: 'middle', maxWidth: 940 });
                    text(ctx, `${meta.rangeLabel} · ${gi.member_count ? (gi.member_count_estimated ? '约' : '') + fmt(gi.member_count) + ' 名成员' : ''} · 期内 ${fmt(gi.active_speakers)} 人冒泡`, 1080 / 2, avatarY + 250, { size: 23, color: T.sub, align: 'center', baseline: 'middle', maxWidth: 940 });
                }

                // 2×2 核心宫格
                const tiles = [
                    { label: '正常聊天消息', val: fmt(bs.total_messages), unit: '条', sub: `不含系统提示 ${fmt(bs.system_count)} 条` },
                    { label: '全群累计字数', val: wanText(bs.total_words), unit: '', sub: `仅文本/引用/转发字符（含标点）` },
                    { label: '发言群友', val: fmt(bs.speaker_count), unit: '人', sub: `去重发言人数 · 人均 ${fmt(Math.round(bs.total_messages / Math.max(1, bs.speaker_count)))} 条` },
                    { label: '活跃天数', val: fmt(bs.active_days), unit: '天', sub: `占 ${fmt(bs.range_days)} 天区间 ${bs.active_day_ratio}%` }
                ];
                const gridTop = avatarY + 288;
                const cw = 464, ch = H > 1200 ? 180 : 164, gx = 24, gy = 20;
                tiles.forEach((t, i) => {
                    const x = 64 + (i % 2) * (cw + gx);
                    const y = gridTop + Math.floor(i / 2) * (ch + gy);
                    fillBox(ctx, x, y, cw, ch, 28, T.card, T);
                    text(ctx, t.label, x + 32, y + 30, { size: 22, weight: 600, color: T.sub, baseline: 'middle' });
                    const valSize = H > 1200 ? 54 : 46;
                    text(ctx, t.val, x + 32, y + ch * 0.54, { size: valSize, weight: 800, color: T.title, baseline: 'middle', numeric: true, maxWidth: cw - 130 });
                    if (t.unit) {
                        const vw = Math.min(cw - 130, textWidth(ctx, t.val, valSize, 800, true));
                        text(ctx, t.unit, x + 32 + vw + 12, y + ch * 0.54 + 4, { size: 22, weight: 700, color: T.accent, baseline: 'middle' });
                    }
                    text(ctx, t.sub, x + 32, y + ch - 26, { size: 18, color: T.muted, baseline: 'middle', maxWidth: cw - 64 });
                });

                // 群像标签条（群报告发到群里，不突出任何个人）
                const tagWords = [];
                if (bs.night_ratio_pct >= 14) tagWords.push('夜猫子浓度高');
                else tagWords.push('白天党为主力');
                if (bs.sticker_ratio_pct >= 20) tagWords.push('斗图氛围拉满');
                if (bs.top10_share >= 55) tagWords.push('头部话事人带队');
                else tagWords.push('百花齐放的群聊');
                const stripBoxH = H > 1200 ? 92 : Math.max(56, (H - 118) - (gridTop + 2 * (ch + gy) + 4));
                const stripBoxY = H > 1200
                    ? Math.min(gridTop + 2 * (ch + gy) + 24, H - 122 - stripBoxH)
                    : gridTop + 2 * (ch + gy) + 4;
                fillBox(ctx, 64, stripBoxY, 952, stripBoxH, 28, T.soft, null, false);
                const midY = stripBoxY + stripBoxH / 2;
                text(ctx, gi.is_merged ? `群聊合并年度报告 · ${mergedCount} 个群一起聊过的日子` : '群聊年度报告 · 一起聊过的日子', 92, midY, { size: 21, weight: 800, color: T.title, baseline: 'middle', maxWidth: 500 });
                text(ctx, tagWords.join(' · '), 1016, midY, { size: 19, weight: 700, color: T.accent, align: 'right', baseline: 'middle', maxWidth: 420 });
            },

            gOverview(ctx, T, meta, data, H) {
                const bs = data.basic_stats || {};
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '这个群有多热闹？', `正常消息 ${fmt(bs.total_messages)} 条 · 另有系统提示 ${fmt(bs.system_count)} 条未计入`);
                const items = [
                    { label: '活跃日均消息', val: fmt(bs.avg_per_day), sub: '总消息 ÷ 有发言天数' },
                    { label: '自然日均消息', val: fmt(bs.avg_per_calendar_day), sub: `共跨 ${fmt(bs.range_days)} 个自然日` },
                    { label: '深夜消息占比', val: `${bs.night_ratio_pct}%`, sub: `23:00–06:00 共 ${fmt(bs.night_count)} 条` },
                    { label: '图片表情占比', val: `${bs.sticker_ratio_pct}%`, sub: `图片+表情共 ${fmt(bs.sticker_count)} 条` },
                    { label: 'Top10 集中度', val: `${bs.top10_share}%`, sub: `发言前 10 人占全群比例` },
                    { label: '平均句长（含标点）', val: String(bs.avg_msg_len ?? 0), sub: '仅文本/引用/转发字数分母' }
                ];
                const cols = 3, cw = 304, ch = H > 1200 ? 205 : 182, gx = 20, gy = 20;
                items.forEach((it, i) => {
                    const x = 64 + (i % cols) * (cw + gx);
                    const y = 248 + Math.floor(i / cols) * (ch + gy);
                    fillBox(ctx, x, y, cw, ch, 24, T.card, T);
                    text(ctx, it.label, x + 24, y + 38, { size: 21, weight: 600, color: T.sub, baseline: 'middle' });
                    text(ctx, it.val, x + 24, y + 100, { size: 46, weight: 800, color: T.title, baseline: 'middle', numeric: true, maxWidth: cw - 48 });
                    text(ctx, it.sub, x + 24, y + ch - 32, { size: 17, color: T.muted, baseline: 'middle', maxWidth: cw - 48 });
                });

                // 消息类型构成
                const boxY = 248 + 2 * (ch + gy) + 8;
                const boxH = (H - 122) - boxY;
                fillBox(ctx, 64, boxY, 952, boxH, 28, T.card, T);
                text(ctx, '消息成分构成（按原始消息类型统计）', 96, boxY + 38, { size: 23, weight: 700, color: T.title, baseline: 'middle' });
                const typePairs = TK.normalizeTypes(bs.type_distribution || {});
                const totalType = typePairs.reduce((s, p) => s + p[1], 0) || 1;
                const barX = 96, barW = 888, barY = boxY + 74;
                const colors = [T.accentStrong, T.accent, '#10b981', '#f59e0b', '#0ea5e9', '#ec4899', '#a855f7'];
                let accX = barX;
                typePairs.forEach(([lbl, v], i) => {
                    const segW = barW * (v / totalType);
                    if (segW <= 0) return;
                    ctx.save();
                    ctx.fillStyle = colors[i % colors.length];
                    ctx.fillRect(accX, barY, Math.max(0, segW - 2), 34);
                    ctx.restore();
                    accX += segW;
                });
                const perRow = 3;
                typePairs.slice(0, 9).forEach(([lbl, v], i) => {
                    const lx = 96 + (i % perRow) * 298;
                    const ly = barY + 66 + Math.floor(i / perRow) * 40;
                    if (ly > boxY + boxH - 20) return;
                    fillBox(ctx, lx, ly - 10, 16, 16, 4, colors[i % colors.length], null, false);
                    text(ctx, `${lbl} ${(v / totalType * 100).toFixed(1)}%`, lx + 24, ly - 2, { size: 19, color: T.sub, baseline: 'middle', maxWidth: 260, numeric: true });
                });
            },

            gTopSpeakers(ctx, T, meta, data, H) {
                const list = (data.member_rankings?.by_messages || []).slice(0, 10);
                const maxV = Math.max(...list.map(r => Number(r.value) || 0), 1);
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '群友发言榜 Top 10', '按群内正常消息条数 · 优先展示群昵称');
                const top = H > 1200 ? 254 : 238;
                const bottom = H - 116;
                const n = list.length || 1;
                const step = (bottom - top) / n;
                const rowH = Math.min(98, step - 7);
                list.forEach((item, i) => {
                    const y = top + i * step;
                    fillBox(ctx, 64, y, 952, rowH, 20, i === 0 ? T.soft : T.card, T, false);
                    const rankColor = i === 0 ? '#d97706' : i === 1 ? '#64748b' : i === 2 ? '#b45309' : T.muted;
                    text(ctx, String(i + 1), 104, y + rowH / 2, { size: 27, weight: 800, color: rankColor, align: 'center', baseline: 'middle', numeric: true });
                const p = personFor(item, meta, i);
                drawAvatarCircle(ctx, p, 152, y + rowH / 2, Math.min(26, rowH * 0.34), images, T, i === 0 ? T.accentStrong : null);
                const valStr = `${fmt(item.value)} 条`;
                const valW = textWidth(ctx, valStr, 25, 800, true);
                const nameX = 194;
                const nameMax = 996 - valW - 22 - nameX;
                text(ctx, p.name, nameX, y + rowH * 0.34, { size: 23, weight: 700, color: T.title, baseline: 'middle', maxWidth: nameMax });
                    const origLabel = data.group_info?.platform === 'qq' ? 'QQ昵称：' : '微信昵称：';
                    const sub = item.wechat_name ? `${origLabel}${item.wechat_name}` : (item.group_card ? '群名片（群昵称）' : '');
                    text(ctx, sub, nameX, y + rowH * 0.75, { size: 15, color: T.muted, baseline: 'middle', maxWidth: Math.min(420, nameMax) });
                    text(ctx, valStr, 996, y + rowH * 0.34, { size: 24, weight: 800, color: T.accent, align: 'right', baseline: 'middle', numeric: true });
                    text(ctx, `${fmt(item.words)} 字`, 996, y + rowH * 0.75, { size: 15, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
                    const barW = 952 * (item.value / maxV);
                    fillBox(ctx, 64, y + rowH - 3, barW, 3, 1.5, hexAlpha(T.accentStrong, 0.35), null, false);
                });
            },

            gTitles(ctx, T, meta, data, H) {
                const mr = data.member_rankings || {};
                const cards = [
                    { icon: '🌙', title: '深夜守夜人', it: mr.by_night?.[0], val: v => `${fmt(v)} 条`, unit: '深夜发言', sub: '23:00–06:00 最活跃', color: '#6366f1' },
                    { icon: '🌅', title: '早起卷王', it: mr.by_morning?.[0], val: v => `${fmt(v)} 条`, unit: '早安发言', sub: '06:00–09:00 最早开聊', color: '#f59e0b' },
                    { icon: '🔫', title: '连发机关枪', it: mr.by_burst?.[0], val: v => `${fmt(v)} 条`, unit: '最大连发', sub: '相邻间隔 ≤10 分钟', color: '#ef4444' },
                    { icon: '🖼️', title: '斗图达人', it: mr.sticker_top?.[0], val: v => `${fmt(v)} 张`, unit: '图片与表情', sub: '图多话不多', color: '#10b981' },
                    { icon: '📅', title: '全勤小标兵', it: mr.by_active_days?.[0], val: v => `${fmt(v)} 天`, unit: '发言天数', sub: '群内出勤率天花板', color: '#0ea5e9' },
                    { icon: '✍️', title: '码字冠军', it: mr.by_words?.[0], val: v => wanText(v), unit: '累计字数', sub: '文字输出担当', color: '#8b5cf6' }
                ];
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '群友特色称号墙', '每个群都有这六种宝藏群友（优先用群昵称）');
                const cols = 3, cw = 304, gx = 20, gy = 24;
                const top = 254;
                const bottom = H - 130;
                const ch = Math.min(390, (bottom - top - gy) / 2);
                cards.forEach((c, i) => {
                    const x = 64 + (i % cols) * (cw + gx);
                    const y = top + Math.floor(i / cols) * (ch + gy);
                    fillBox(ctx, x, y, cw, ch, 26, T.card, T);
                    pill(ctx, `${c.icon} ${c.title}`, x + 20, y + 20, { bg: hexAlpha(c.color, 0.14), color: c.color, size: 18, h: 36, padX: 12 });
                    const hasIt = Boolean(c.it);
                    const p = c.it ? personFor(c.it, meta, i) : { name: '虚位以待', avatarChar: '?', avatar: '', color: c.color };
                    drawAvatarCircle(ctx, p, x + cw / 2, y + ch * 0.36, 44, images, T, hexAlpha(c.color, 0.35));
                    text(ctx, p.name, x + cw / 2, y + ch * 0.36 + 74, { size: 23, weight: 700, color: T.title, align: 'center', baseline: 'middle', maxWidth: cw - 40 });
                    text(ctx, hasIt ? c.val(c.it.value) : '—', x + cw / 2, y + ch * 0.36 + 124, { size: 36, weight: 800, color: c.color, align: 'center', baseline: 'middle', numeric: true, maxWidth: cw - 40 });
                    text(ctx, hasIt ? `${c.unit} · ${c.sub}` : c.sub, x + cw / 2, y + ch - 28, { size: 16, color: T.muted, align: 'center', baseline: 'middle', maxWidth: cw - 32 });
                });
            },

            gMonthlyMvp(ctx, T, meta, data, H) {
                const mvp = data.monthly_mvp || [];
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '每月话事人', '每个月撑起群聊话题量的那位群友');
                const cols = mvp.length > 6 ? 4 : 3, gx = 18, gy = 16;
                const cw = (952 - gx * (cols - 1)) / cols;
                const top = 248;
                const bottom = H - 124;
                if (!mvp.length) {
                    text(ctx, '暂无月度话事人数据', 540, (top + bottom) / 2, { size: 26, color: T.muted, align: 'center' });
                    return;
                }
                const rows = Math.max(1, Math.ceil(mvp.length / cols));
                // 预留底部「逐月走势」参考条区域，避免月份少时下半部太空
                const ch = rows <= 2 ? Math.min(168, (bottom - top - (rows - 1) * gy - 210) / rows) : Math.min(146, (bottom - top - (rows - 1) * gy - 210) / rows);
                const gridEnd = top + rows * ch + (rows - 1) * gy;
                mvp.forEach((m, i) => {
                    const x = 64 + (i % cols) * (cw + gx);
                    const y = top + Math.floor(i / cols) * (ch + gy);
                    fillBox(ctx, x, y, cw, ch, 22, T.card, T);
                    pill(ctx, m.label, x + 16, y + 14, { bg: T.soft, color: T.accent, size: 17, h: 32, padX: 11 });
                    text(ctx, '👑', x + cw - 18, y + 30, { size: 22, align: 'right', baseline: 'middle' });
                    const p = personFor(m, meta, i);
                    drawAvatarCircle(ctx, p, x + 40, y + ch * 0.64, 25, images, T);
                    text(ctx, p.name, x + 74, y + ch * 0.56, { size: 21, weight: 700, color: T.title, baseline: 'middle', maxWidth: cw - 88 });
                    text(ctx, `${fmt(m.count)} 条 · ${m.share_pct}%`, x + 74, y + ch * 0.8, { size: 15, color: T.muted, baseline: 'middle', maxWidth: cw - 88, numeric: true });
                });
                // 底部月度消息量柱状图（直观对照话事人月份）
                const barTop = gridEnd + 18;
                const barH = bottom - barTop;
                if (barH >= 120) {
                    fillBox(ctx, 64, barTop, 952, barH, 24, T.card, T);
                    text(ctx, '对照：全群逐月消息条数走势', 90, barTop + 28, { size: 19, weight: 700, color: T.title, baseline: 'middle' });
                    const months = data.time_analysis?.monthly_distribution || [];
                    drawBarsVertical(ctx, months.map(m => `${parseInt(m.month.slice(5, 7), 10)}月`), months.map(m => m.messages), { x: 80, y: barTop + 36, w: 920, h: barH - 42 }, T, { showValues: false, labelSize: 14, maxBar: 30, padB: 34 });
                }
            },

            gRhythm(ctx, T, meta, data, H) {
                const ta = data.time_analysis || {};
                const months = Array.isArray(ta.monthly_distribution) ? ta.monthly_distribution : [];
                const hourly = Array.isArray(ta.hourly_distribution) ? ta.hourly_distribution : [];
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '全群时间节奏', '全群什么时候最爱聊（不含系统提示）');
                const box1H = H > 1200 ? 430 : 360;
                fillBox(ctx, 64, 248, 952, box1H, 28, T.card, T);
                text(ctx, '逐月发言条数', 96, 286, { size: 22, weight: 700, color: T.title, baseline: 'middle' });
                const labels = months.map(m => `${parseInt(m.month.slice(5, 7), 10)}月`);
                const vals = months.map(m => m.messages || 0);
                let hiIdx = 0;
                vals.forEach((v, i) => { if (v > vals[hiIdx]) hiIdx = i; });
                drawBarsVertical(ctx, labels, vals, { x: 80, y: 298, w: 920, h: box1H - 62 }, T, { showValues: true, valueSize: 15, labelSize: 16, highlightIdx: hiIdx });

                const box2Y = 248 + box1H + 20;
                const box2H = (H - 128) - box2Y;
                fillBox(ctx, 64, box2Y, 952, box2H, 28, T.card, T);
                text(ctx, '全群 24 小时消息分布', 96, box2Y + 34, { size: 22, weight: 700, color: T.title, baseline: 'middle' });
                text(ctx, `最热闹时段 ${peakIndex(hourly)}:00（${fmt(hourly[peakIndex(hourly)])} 条）`, 984, box2Y + 34, { size: 18, color: T.accent, weight: 700, align: 'right', baseline: 'middle' });
                drawLineArea(ctx, hourly.length === 24 ? hourly : new Array(24).fill(0), { x: 84, y: box2Y + 52, w: 912, h: box2H - 68 }, T.accentStrong, T);
            },

            gCalendar(ctx, T, meta, data, H) {
                const ta = data.time_analysis || {};
                const hl = data.highlights || {};
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '全群热力日历', '每一天的群消息热度（按正常聊天消息统计）');
                fillBox(ctx, 64, 250, 952, H > 1200 ? 470 : 360, 28, T.card, T);
                drawHeatmapGrid(ctx, T, ta.daily_distribution || {}, { x: 128, y: 314, w: 860 }, meta);
                // 图例
                text(ctx, '少', 830, H > 1200 ? 680 : 574, { size: 16, color: T.muted, baseline: 'middle', align: 'right' });
                for (let i = 0; i < 4; i++) {
                    fillBox(ctx, 840 + i * 24, (H > 1200 ? 680 : 574) - 8, 16, 16, 4, hexAlpha(T.accentStrong, 0.2 + i * 0.27), null, false);
                }
                text(ctx, '多', 940, H > 1200 ? 680 : 574, { size: 16, color: T.muted, baseline: 'middle' });

                const cardsTop = H > 1200 ? 756 : 636;
                const cardH = H - 128 - cardsTop;
                const days = hl.peak_days || [];
                const streak = hl.longest_streak || {};
                const items = [
                    { label: '最沸腾的一天', val: days[0]?.date || '-', sub: `当日 ${fmt(days[0]?.count || 0)} 条消息` },
                    { label: '第二热闹的一天', val: days[1]?.date || '-', sub: `当日 ${fmt(days[1]?.count || 0)} 条消息` },
                    { label: '最长连续不断聊', val: `${fmt(streak.days || 0)} 天`, sub: `${streak.start || ''} 起连续有消息` }
                ];
                items.forEach((it, i) => {
                    const w = 304;
                    const x = 64 + i * (w + 20);
                    fillBox(ctx, x, cardsTop, w, cardH, 24, T.card, T);
                    text(ctx, it.label, x + 22, cardsTop + 40, { size: 20, color: T.sub, baseline: 'middle' });
                    text(ctx, it.val, x + 22, cardsTop + Math.min(110, cardH * 0.48), { size: 30, weight: 800, color: T.title, baseline: 'middle', numeric: true, maxWidth: w - 44 });
                    text(ctx, it.sub, x + 22, cardsTop + cardH - 38, { size: 17, color: T.muted, baseline: 'middle', maxWidth: w - 44 });
                });
            },

            gWords(ctx, T, meta, data, H) {
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '全群高频词云', '大家在群里最爱聊什么（点击网页词云可看原句）');
                const cloudH = H > 1200 ? 780 : 660;
                fillBox(ctx, 64, 248, 952, cloudH, 28, T.card, T);
                layoutWordCloud(ctx, data.vocabulary?.keywords || [], { x: 88, y: 266, w: 904, h: cloudH - 36 }, T);
            },

            // ---------------- 扩展卡（完整全维度模式） ----------------
            gNightMorning(ctx, T, meta, data, H) {
                const mr = data.member_rankings || {};
                drawTwoColumnSplit(ctx, T, meta, data, H, '昼夜双峰榜', '左：深夜守夜（23–6点） · 右：早起卷王（6–9点）', [
                    { title: '🌙 深夜守夜人 Top 8', list: mr.by_night, unit: '条深夜' },
                    { title: '🌅 早起卷王 Top 8', list: mr.by_morning, unit: '条早安' }
                ]);
            },

            gBurstSticker(ctx, T, meta, data, H) {
                drawTwoColumnSplit(ctx, T, meta, data, H, '连发与斗图榜', '同一人的最大连发条数 vs 图片+表情条数', [
                    { title: '🔫 连发机关枪', list: data.member_rankings?.by_burst, unit: '连发' },
                    { title: '🖼️ 斗图达人', list: data.member_rankings?.sticker_top, unit: '张图' }
                ]);
            },

            gWordsRank(ctx, T, meta, data, H) {
                drawTwoColumnSplit(ctx, T, meta, data, H, '码字与全勤榜', '累计字数最多 vs 发言天数最多', [
                    { title: '✍️ 码字字数王', list: data.member_rankings?.by_words, format: v => wanText(v) },
                    { title: '📅 全勤签到王', list: data.member_rankings?.by_active_days, unit: '天' }
                ]);
            },

            gHighlights(ctx, T, meta, data, H) {
                const hl = data.highlights || {};
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, '群聊高光时刻', '那些群里最沸腾的日子与瞬间');
                const top = 254;
                const cardH = 104;
                (hl.peak_days || []).forEach((d, i) => {
                    const y = top + i * (cardH + 14);
                    fillBox(ctx, 64, y, 952, cardH, 22, T.card, T, false);
                    pill(ctx, `TOP ${i + 1}`, 88, y + 32, { bg: i === 0 ? T.accentStrong : T.soft, color: i === 0 ? '#fff' : T.accent, size: 18, h: 38 });
                    text(ctx, d.date, 216, y + cardH / 2, { size: 30, weight: 800, color: T.title, baseline: 'middle', numeric: true });
                    text(ctx, `${fmt(d.count)} 条（占全期 ${d.share_pct}%）`, 996, y + cardH / 2, { size: 23, weight: 700, color: T.accent, align: 'right', baseline: 'middle', numeric: true });
                });
                const boxY = top + 5 * (cardH + 14) + 8;
                const boxH = (H - 128) - boxY;
                fillBox(ctx, 64, boxY, 952, boxH, 26, T.card, T);
                const lt = hl.longest_text || {};
                text(ctx, '📜 全群最长的一条文字', 94, boxY + 36, { size: 23, weight: 700, color: T.title, baseline: 'middle' });
                text(ctx, `${lt.name || '群友'} · ${lt.date || ''} · 共 ${fmt(lt.length || 0)} 字`, 94, boxY + 76, { size: 19, color: T.sub, baseline: 'middle', maxWidth: 892 });
                const snippet = `“${lt.snippet || ''}”`;
                text(ctx, snippet, 94, boxY + 120, { size: 22, color: T.muted, maxWidth: 892 });
                if (boxH > 190) text(ctx, '注：仅展示前 80 字预览，避免断章取义；完整原句可在网页报告查看。', 94, boxY + boxH - 30, { size: 17, color: T.muted, baseline: 'middle' });
            },

            gLurkers(ctx, T, meta, data, H) {
                const list = (data.silent_members_preview || []).slice(0, 20);
                drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, `潜水围观团 · ${fmt(data.silent_count)} 人`, '在群里潜水未冒泡的群友（随机展示部分头像）');
                const cols = 5, cw = (952 - 4 * 18) / cols, gx = 18, gy = 22;
                const top = 260;
                const bottom = H - 130;
                const rows = Math.ceil(list.length / cols) || 1;
                const ch = Math.min(190, (bottom - top - (rows - 1) * gy) / rows);
                list.forEach((s, i) => {
                    const x = 64 + (i % cols) * (cw + gx);
                    const y = top + Math.floor(i / cols) * (ch + gy);
                    fillBox(ctx, x, y, cw, ch, 20, T.card, T, false);
                    const p = personFor(s, meta, i);
                    drawAvatarCircle(ctx, p, x + cw / 2, y + ch * 0.38, 36, images, T);
                    text(ctx, p.name, x + cw / 2, y + ch - 32, { size: 18, weight: 600, color: T.title, align: 'center', baseline: 'middle', maxWidth: cw - 16 });
                });
            }
        };

        function peakIndex(arr) {
            let bi = 0;
            (arr || []).forEach((v, i) => { if (v > arr[bi]) bi = i; });
            return bi;
        }

        function drawTwoColumnSplit(ctx, T, meta, data, H, title, subtitle, colsDef) {
            // colsDef[i].format 可选自定义数值格式；否则显示 value + unit
            drawBackground(ctx, T, 1080, H, 11);
            drawStandardHeader(ctx, T, 1080, meta.cardNo, `群聊年报 · ${groupCardTag(data, 6)}`, title, subtitle);
            colsDef.forEach((colDef, cIdx) => {
                const x0 = 64 + cIdx * 488;
                text(ctx, colDef.title, x0, 272, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
                const top = 300, bottom = H - 130;
                const n = 8;
                const rh = Math.min(84, (bottom - top) / n - 8);
                (colDef.list || []).slice(0, n).forEach((it, i) => {
                    const y = top + i * (rh + 8);
                    fillBox(ctx, x0, y, 464, rh, 20, T.card, T, false);
                    text(ctx, String(i + 1), x0 + 26, y + rh / 2, { size: 22, weight: 800, color: i < 3 ? T.accentStrong : T.muted, align: 'center', baseline: 'middle' });
                    const p = personFor(it, meta, i + cIdx * 100);
                    drawAvatarCircle(ctx, p, x0 + 64, y + rh / 2, 23, images, T);
                    const valStr = colDef.format ? colDef.format(it.value) : `${fmt(it.value)} ${colDef.unit || ''}`;
                    text(ctx, p.name, x0 + 96, y + rh * 0.38, { size: 21, weight: 700, color: T.title, baseline: 'middle', maxWidth: 210 });
                    text(ctx, valStr, x0 + 446, y + rh / 2, { size: 21, weight: 800, color: T.accent, align: 'right', baseline: 'middle', numeric: true, maxWidth: 120 });
                    text(ctx, it.wechat_name ? `${data.group_info?.platform === 'qq' ? 'QQ昵称：' : '微信：'}${it.wechat_name}` : `${fmt(it.count)} 条总发言`, x0 + 96, y + rh * 0.76, { size: 15, color: T.muted, baseline: 'middle', maxWidth: 220 });
                });
            });
        }

        // ==================== 目录与口径 ====================
        function buildCatalog(reportData, mode = 'nine') {
            const base = [
                { id: 'gCover', kind: 'group', name: '封面群像', fileSlug: '群聊年报_封面群像', isCore: true },
                { id: 'gOverview', kind: 'group', name: '核心数据一览', fileSlug: '群聊年报_核心数据', isCore: true },
                { id: 'gTopSpeakers', kind: 'group', name: '群友发言榜', fileSlug: '群聊年报_群友发言榜', isCore: true },
                { id: 'gTitles', kind: 'group', name: '特色称号墙', fileSlug: '群聊年报_特色称号', isCore: true },
                { id: 'gMonthlyMvp', kind: 'group', name: '每月话事人', fileSlug: '群聊年报_每月话事人', isCore: true },
                { id: 'gRhythm', kind: 'group', name: '全群时间节奏', fileSlug: '群聊年报_时间节奏', isCore: true },
                { id: 'gCalendar', kind: 'group', name: '全群热力日历', fileSlug: '群聊年报_热力日历', isCore: true },
                { id: 'gWords', kind: 'group', name: '全群词云', fileSlug: '群聊年报_全群词云', isCore: true }
            ];
            if (mode === 'nine') return base;
            const extras = [
                { id: 'gNightMorning', kind: 'group', name: '昼夜双峰榜', fileSlug: '群聊年报_昼夜双峰榜', isCore: false },
                { id: 'gBurstSticker', kind: 'group', name: '连发与斗图榜', fileSlug: '群聊年报_连发斗图榜', isCore: false },
                { id: 'gWordsRank', kind: 'group', name: '码字与全勤榜', fileSlug: '群聊年报_码字全勤榜', isCore: false },
                { id: 'gHighlights', kind: 'group', name: '高光时刻明细', fileSlug: '群聊年报_高光时刻', isCore: false }
            ];
            if ((reportData.silent_members_preview || []).length) {
                extras.push({ id: 'gLurkers', kind: 'group', name: '潜水围观团', fileSlug: '群聊年报_潜水围观团', isCore: false });
            }
            return base.concat(extras);
        }

        function scopeNote(data, def) {
            const gi = data.group_info || {};
            const map = {
                gCover: '口径：仅本群正常消息（含大群不按80人过滤、不含系统提示）；字数仅计文本/引用/转发字符含标点',
                gOverview: '口径：本群正常聊天消息（含图/表情/引用等，不含系统提示）；字数仅计文本/引用/转发字符',
                gTopSpeakers: '口径：本群全部正常消息条数排行（不含系统提示）；群昵称优先，右侧为条数与文本字数',
                gTitles: '口径：深夜23-6点·早起6-9点·连发为相邻≤10分钟最大连发·斗图为图片+表情条数',
                gMonthlyMvp: '口径：每个自然月内本群发言条数第一者（群昵称优先显示），占比为当月条数÷全群当月条数',
                gRhythm: '口径：全群正常聊天消息按本地自然月、小时（0-23点）汇总，不含系统提示消息',
                gCalendar: '口径：本群正常消息按自然日（本地时区）汇总，颜色越深当日条数越多（不含系统提示）',
                gWords: '口径：本群文本/引用清洗分词（去停用词，超约100万字符均匀抽样），词频为分词次数非原句条数',
                gNightMorning: '口径：本群正常消息按小时统计，深夜为23:00-06:00、早起为06:00-09:00；优先显示群昵称',
                gBurstSticker: '口径：连发为同一人相邻发言间隔≤10分钟的最大连续条数；斗图按图片+表情消息条数统计',
                gWordsRank: '口径：字数仅计文本/引用/转发字符（含标点，图片表情计0）；全勤按有发言的自然日计数',
                gHighlights: '口径：单日峰值与最长文本均基于本群正常消息；最长文本仅展示前80字预览避免断章取义',
                gLurkers: '口径：当前群成员快照名单中在期内未发言的 wxid 差集（随机展示）；期间退/入群会有少量误差'
            };
            const baseNote = map[def.id] || `口径：仅统计「${shortGroupName(data, 20)}」所选时段正常聊天消息（不含系统提示），群昵称优先`;
            if (gi.is_merged) {
                const cnt = mergedGroupCount(data);
                return baseNote
                    .replace('口径：', `口径（合并 ${cnt} 个群，并列统计、不分主副，同一好友跨群按一人合并）：`)
                    .replace(/本群/g, '合并群聊');
            }
            return baseNote;
        }

        function renderCard(ctx, T, cardMeta, data, imgMap, H, def) {
            images = imgMap || new Map();
            drawBackground(ctx, T, 1080, H, 17);
            const fn = CARD_DRAW[def.id];
            if (fn) fn(ctx, T, cardMeta, data, H);
            drawFooterLocal(ctx, T, cardMeta, H, def);
            images = new Map();
        }

        // ==================== 原生连续长图（发回群里专用） ====================
        async function renderLongPoster(data, T, meta) {
            const gi = data.group_info || {};
            const bs = data.basic_stats || {};
            const ms = data.my_stats || {};
            const ta = data.time_analysis || {};
            const mr = data.member_rankings || {};
            const W = 1080;
            const margin = 56;
            const cw = W - margin * 2; // 968

            const urls = collectPosterUrls(data, meta);
            images = await TK.loadImageMap(urls, 6000);

            // 预计算高度：分两段画布绘制后裁剪
            const scratchH = 14000;
            const scratch = document.createElement('canvas');
            scratch.width = W;
            scratch.height = scratchH;
            const ctx = scratch.getContext('2d');
            drawBackground(ctx, T, W, scratchH, 51);

            // 通用小节标题
            function sectionHead(y, num, title, sub) {
                fillBox(ctx, margin, y, 50, 50, 14, T.accentStrong, null, false);
                text(ctx, num, margin + 25, y + 26, { size: 24, weight: 800, color: '#ffffff', align: 'center', baseline: 'middle', numeric: true });
                text(ctx, title, margin + 64, y + 25, { size: 34, weight: 800, color: T.title, baseline: 'middle' });
                if (sub) text(ctx, sub, W - margin, y + 28, { size: 19, color: T.muted, align: 'right', baseline: 'middle', maxWidth: 430 });
                return y + 70;
            }

            // ---------- 1. 封面横幅 ----------
            ctx.save();
            const grad = ctx.createLinearGradient(0, 0, W, 620);
            grad.addColorStop(0, hexAlpha(T.accentStrong, 0.18));
            grad.addColorStop(0.55, hexAlpha(T.accent, 0.09));
            grad.addColorStop(1, 'rgba(255,255,255,0)');
            ctx.fillStyle = grad;
            ctx.fillRect(0, 0, W, 620);
            ctx.restore();

            let y = 52;
            pill(ctx, gi.is_merged ? `群聊合并年度报告 · MERGED GROUP REPORT（${Number(gi.merged_count || (gi.merged_groups || []).length || 2)} 个群）` : '群聊年度报告 · GROUP ANNUAL REPORT', margin, y, { bg: T.card, color: T.accent, dot: T.accentStrong, size: 21, h: 44 });
            text(ctx, meta.rangeLabel, W - margin, y + 22, { size: 21, weight: 700, color: T.sub, align: 'right', baseline: 'middle' });

            const heroCardY = y + 72;
            const posterTitleText = groupDisplayName(data);
            const titleMaxW = cw - 240;
            let heroTitleSize = 46, heroTitleLH = 56;
            let heroTitleLines = wrapTextLines(ctx, posterTitleText, titleMaxW, heroTitleSize, 800);
            if (gi.is_merged) {
                while (heroTitleSize > 24 && heroTitleLines.length > 2) {
                    heroTitleSize -= 2;
                    heroTitleLH = Math.round(heroTitleSize * 1.22);
                    heroTitleLines = wrapTextLines(ctx, posterTitleText, titleMaxW, heroTitleSize, 800);
                }
                if (heroTitleLines.length > 2) {
                    heroTitleSize = 24;
                    heroTitleLH = 31;
                    heroTitleLines = wrapTextLines(ctx, posterTitleText, titleMaxW, heroTitleSize, 800);
                }
            } else {
                heroTitleLines = [posterTitleText];
            }
            const titleBlockH = (heroTitleLines.length - 1) * heroTitleLH;
            const heroCardH = 360 + titleBlockH;
            fillBox(ctx, margin, heroCardY, cw, heroCardH, 32, T.card, T);
            const groupAv = meta.privacy === 'real' ? (gi.avatar_url || '') : '';
            drawAvatarCircle(ctx, { name: gi.name, avatar: groupAv, avatarChar: (gi.name || '群').slice(0, 1), color: T.accentStrong }, margin + 108, heroCardY + 112, 66, images, T, T.soft);
            text(ctx, `${gi.platform === 'qq' ? 'QQ 群聊' : '微信群聊'}${gi.is_merged ? '合并' : ''}年度报告`, margin + 200, heroCardY + 70, { size: 22, weight: 700, color: T.accent, baseline: 'middle' });
            heroTitleLines.forEach((ln, i) => {
                text(ctx, ln, margin + 200, heroCardY + 126 + i * heroTitleLH, { size: heroTitleSize, weight: 800, color: T.title, baseline: 'middle', maxWidth: titleMaxW });
            });
            const memberLabel = gi.member_count ? `${gi.member_count_estimated ? '约' : ''}${fmt(gi.member_count)} 名成员` : '成员数未知';
            text(ctx, `${memberLabel} · 期内 ${fmt(gi.active_speakers)} 人冒泡 · 我的群内昵称：${ms.name || '我'}`, margin + 200, heroCardY + 178 + titleBlockH, { size: 20, color: T.sub, baseline: 'middle', maxWidth: titleMaxW });

            const kpis = [
                { l: '正常聊天消息', v: fmt(bs.total_messages), s: '不含系统提示' },
                { l: '全群聊天字数', v: wanText(bs.total_words), s: '文本/引用含标点' },
                { l: '发言群友数', v: fmt(bs.speaker_count), s: '去重发言人数' },
                { l: '活跃天数', v: fmt(bs.active_days), s: `占区间 ${bs.active_day_ratio}%` }
            ];
            kpis.forEach((k, i) => {
                const kw = (cw - 48) / 4;
                const kx = margin + 24 + i * kw;
                const kpiY = heroCardY + 226 + titleBlockH;
                fillBox(ctx, kx, kpiY, kw - 12, 106, 20, T.soft, null, false);
                text(ctx, k.l, kx + 16, kpiY + 24, { size: 17, color: T.sub, baseline: 'middle' });
                text(ctx, k.v, kx + 16, kpiY + 64, { size: 34, weight: 800, color: T.title, baseline: 'middle', numeric: true, maxWidth: kw - 40 });
                text(ctx, k.s, kx + 16, kpiY + 92, { size: 14, color: T.muted, baseline: 'middle' });
            });
            y = heroCardY + heroCardH + 34;
            text(ctx, gi.is_merged
                ? `口径：由 ${mergedGroupCount(data)} 个群合并统计（同一微信/QQ 好友跨群按同一人合并，不分主副）；${meta.startStr} 至 ${meta.endStr} 全部正常聊天消息（含大群，不按80人过滤，不含系统提示 ${fmt(bs.system_count)} 条）。`
                : `口径：仅「${gi.name || '本群'}」${meta.startStr} 至 ${meta.endStr} 全部正常聊天消息（含大群，不按80人过滤，不含系统提示 ${fmt(bs.system_count)} 条）。`, margin + 6, y, { size: 17, color: T.muted, baseline: 'middle', maxWidth: cw });
            y += 52;

            // ---------- 2. 群友发言荣耀 Top10 ----------
            y = sectionHead(y, '01', '群友发言荣耀 Top 10', '按本群正常消息条数 · 群昵称优先');
            const topList = (mr.by_messages || []).slice(0, 10);
            const topRows = Math.max(1, Math.ceil(topList.length / 2));
            const g2W = (cw - 20) / 2, cardH = 104;
            topList.forEach((it, i) => {
                const x = margin + (i % 2) * (g2W + 20);
                const cy = y + Math.floor(i / 2) * (cardH + 14);
                fillBox(ctx, x, cy, g2W, cardH, 22, T.card, T);
                text(ctx, String(i + 1), x + 30, cy + cardH / 2, { size: 26, weight: 800, color: i < 3 ? T.accentStrong : T.muted, align: 'center', baseline: 'middle', numeric: true });
                const p = personFor(it, meta, i);
                drawAvatarCircle(ctx, p, x + 76, cy + cardH / 2, 30, images, T);
                const valStr = `${fmt(it.value)} 条`;
                const vw = textWidth(ctx, valStr, 25, 800, true);
                const nameMax = x + g2W - 20 - vw - 16 - (x + 118);
                text(ctx, p.name, x + 118, cy + 40, { size: 22, weight: 700, color: T.title, baseline: 'middle', maxWidth: Math.max(80, nameMax) });
                text(ctx, it.wechat_name ? `${gi.platform === 'qq' ? 'QQ昵称：' : '微信：'}${it.wechat_name}` : '', x + 118, cy + 74, { size: 15, color: T.muted, baseline: 'middle', maxWidth: Math.min(220, Math.max(80, nameMax)) });
                text(ctx, valStr, x + g2W - 20, cy + 42, { size: 22, weight: 800, color: T.accent, align: 'right', baseline: 'middle', numeric: true });
                text(ctx, `${fmt(it.words)} 字`, x + g2W - 20, cy + 75, { size: 16, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
            });
            y += topRows * (cardH + 14) + 18;

            // ---------- 3. 六大特色称号 ----------
            y = sectionHead(y, '02', '群友特色称号墙', '每个群都有的六种宝藏群友');
            const titleDefs = [
                { t: '🌙 深夜守夜人', list: mr.by_night, u: '条深夜', sub: '23:00–06:00' },
                { t: '🌅 早起卷王', list: mr.by_morning, u: '条早安', sub: '06:00–09:00' },
                { t: '🔫 连发机关枪', list: mr.by_burst, u: '条连发', sub: '间隔≤10分钟' },
                { t: '🖼️ 斗图达人', list: mr.sticker_top, u: '张图', sub: '图片+表情' },
                { t: '📅 全勤标兵', list: mr.by_active_days, u: '天', sub: '发言天数' },
                { t: '✍️ 码字冠军', list: mr.by_words, u: '', sub: '累计字数', wan: true }
            ];
            const g3W = (cw - 36) / 3, g3H = 236;
            titleDefs.forEach((d, i) => {
                const x = margin + (i % 3) * (g3W + 18);
                const cy = y + Math.floor(i / 3) * (g3H + 18);
                fillBox(ctx, x, cy, g3W, g3H, 24, T.card, T);
                text(ctx, d.t, x + 20, cy + 32, { size: 21, weight: 700, color: T.accent, baseline: 'middle' });
                const it = d.list && d.list[0];
                const p = it ? personFor(it, meta, i) : { name: '虚位以待', avatarChar: '?', avatar: '', color: T.accent };
                drawAvatarCircle(ctx, p, x + g3W / 2, cy + 96, 36, images, T);
                text(ctx, p.name, x + g3W / 2, cy + 156, { size: 22, weight: 700, color: T.title, align: 'center', baseline: 'middle', maxWidth: g3W - 32 });
                text(ctx, it ? `${d.wan ? wanText(it.value) : fmt(it.value) + d.u}` : '—', x + g3W / 2, cy + 194, { size: 25, weight: 800, color: T.title, align: 'center', baseline: 'middle', numeric: true, maxWidth: g3W - 30 });
            });
            y += 2 * (g3H + 18) + 20;

            // ---------- 4. 每月话事人 ----------
            const mvp = data.monthly_mvp || [];
            if (mvp.length) {
                y = sectionHead(y, '03', '每月话事人', '每个月发言条数第一名的群友');
                const mW = (cw - 36) / 3, mH = 100;
                const mRows = Math.ceil(mvp.length / 3);
                mvp.forEach((m, i) => {
                    const x = margin + (i % 3) * (mW + 18);
                    const cy = y + Math.floor(i / 3) * (mH + 14);
                    fillBox(ctx, x, cy, mW, mH, 20, T.card, T, false);
                    pill(ctx, m.label, x + 14, cy + 16, { bg: T.soft, color: T.accent, size: 16, h: 30, padX: 10 });
                    text(ctx, `${fmt(m.count)}条`, x + mW - 14, cy + 31, { size: 16, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
                    const p = personFor(m, meta, i);
                    drawAvatarCircle(ctx, p, x + 38, cy + 64, 20, images, T);
                    text(ctx, p.name, x + 66, cy + 64, { size: 20, weight: 700, color: T.title, baseline: 'middle', maxWidth: mW - 80 });
                });
                y += mRows * (mH + 14) + 18;
            }

            // ---------- 5. 我在本群的成绩单 ----------
            y = sectionHead(y, mvp.length ? '04' : '03', '我在本群的成绩单', `我的群内昵称：${ms.name || '我'}`);
            const myBoxH = 290;
            fillBox(ctx, margin, y, cw, myBoxH, 28, T.card, T);
            const myAv = meta.privacy === 'real' ? (ms.avatar || '') : '';
            drawAvatarCircle(ctx, { name: ms.name || '我', avatar: myAv, avatarChar: (ms.name || '我').slice(0, 1), color: T.accentStrong }, margin + 92, y + 90, 50, images, T, T.soft);
            text(ctx, ms.name || '我', margin + 164, y + 74, { size: 30, weight: 800, color: T.title, baseline: 'middle', maxWidth: 560 });
            text(ctx, `发言第 ${fmt(ms.rank_by_messages)} / ${fmt(ms.total_speakers)} 名 · 超过 ${fmt(ms.beat_pct)}% 群友`, margin + 164, y + 118, { size: 19, color: T.accent, weight: 700, baseline: 'middle', maxWidth: 560 });

            const myMetrics = [
                { l: '我的发言', v: `${fmt(ms.message_count)} 条`, s: `占全群 ${ms.share_pct}%` },
                { l: '我的字数', v: wanText(ms.word_count), s: `字数第 ${fmt(ms.rank_by_words)} 名` },
                { l: '发言天数', v: `${fmt(ms.active_days)} 天`, s: `占活跃天 ${ms.active_day_ratio}%` }
            ];
            myMetrics.forEach((m, i) => {
                const bx = margin + 22 + i * 308;
                fillBox(ctx, bx, y + 166, 294, 96, 18, T.soft, null, false);
                text(ctx, m.l, bx + 16, y + 188, { size: 16, color: T.sub, baseline: 'middle' });
                text(ctx, m.s, bx + 278, y + 188, { size: 14, color: T.muted, align: 'right', baseline: 'middle', maxWidth: 140 });
                text(ctx, m.v, bx + 16, y + 230, { size: 28, weight: 800, color: T.title, baseline: 'middle', numeric: true, maxWidth: 262 });
            });
            text(ctx, `我的最活跃小时：${Number(ms.most_active_hour ?? 0)}:00`, margin + cw - 26, y + 42, { size: 18, color: T.muted, align: 'right', baseline: 'middle' });
            y += myBoxH + 38;

            // ---------- 6. 全群时间节奏 ----------
            y = sectionHead(y, '05', '全群时间节奏', '全群正常消息按月份与小时分布');
            const boxH1 = 320;
            fillBox(ctx, margin, y, cw, boxH1, 26, T.card, T);
            text(ctx, '逐月发言趋势', margin + 24, y + 32, { size: 22, weight: 700, color: T.title, baseline: 'middle' });
            const months = Array.isArray(ta.monthly_distribution) ? ta.monthly_distribution : [];
            drawBarsVertical(ctx, months.map(m => `${parseInt(m.month.slice(5, 7), 10)}月`), months.map(m => m.messages), { x: margin + 14, y: y + 42, w: cw - 28, h: boxH1 - 54 }, T, { labelSize: 15, valueSize: 14, maxBar: 34 });
            y += boxH1 + 20;

            const halfW = (cw - 20) / 2, boxH2 = 320;
            fillBox(ctx, margin, y, halfW, boxH2, 26, T.card, T);
            text(ctx, '24 小时分布', margin + 22, y + 32, { size: 21, weight: 700, color: T.title, baseline: 'middle' });
            drawLineArea(ctx, ta.hourly_distribution?.length === 24 ? ta.hourly_distribution : new Array(24).fill(0), { x: margin + 12, y: y + 46, w: halfW - 24, h: boxH2 - 60 }, T.accentStrong, T);

            const x2 = margin + halfW + 20;
            fillBox(ctx, x2, y, halfW, boxH2, 26, T.card, T);
            text(ctx, '星期分布（周一到周日）', x2 + 22, y + 32, { size: 21, weight: 700, color: T.title, baseline: 'middle' });
            drawBarsVertical(ctx, ['一', '二', '三', '四', '五', '六', '日'], (ta.weekday_distribution || []).slice(0, 7), { x: x2 + 8, y: y + 46, w: halfW - 16, h: boxH2 - 60 }, T, { labelSize: 16, maxBar: 32 });
            y += boxH2 + 38;

            // ---------- 7. 全群热力日历 ----------
            y = sectionHead(y, '06', '全群热力日历', '颜色越深代表当天群里聊得越热闹');
            fillBox(ctx, margin, y, cw, 230, 26, T.card, T);
            drawHeatmapGrid(ctx, T, ta.daily_distribution || {}, { x: margin + 64, y: y + 50, w: cw - 90 }, meta);
            const hl = data.highlights || {};
            text(ctx, `最沸腾一天：${hl.peak_days?.[0]?.date || '-'}（${fmt(hl.peak_days?.[0]?.count || 0)} 条） · 最长连续不断聊：${fmt(hl.longest_streak?.days || 0)} 天`, margin + 26, y + 200, { size: 19, color: T.sub, baseline: 'middle', maxWidth: cw - 52 });
            y += 230 + 38;

            // ---------- 8. 全群词云 ----------
            y = sectionHead(y, '07', '全群词云', '大家在群里最爱聊什么');
            fillBox(ctx, margin, y, cw, 410, 26, T.card, T);
            layoutWordCloud(ctx, data.vocabulary?.keywords || [], { x: margin + 20, y: y + 14, w: cw - 40, h: 382 }, T);
            y += 410 + 18;
            text(ctx, '我在本群的高频词：', margin + 6, y + 20, { size: 20, weight: 700, color: T.title, baseline: 'middle' });
            let px = margin + 160, py = y;
            (data.vocabulary?.my_keywords || []).slice(0, 9).forEach(k => {
                const word = String(k.word || k.name || '');
                if (!word) return;
                const w = textWidth(ctx, word, 19, 700) + 34;
                if (px + w > W - margin) { px = margin; py += 44; }
                px += pill(ctx, word, px, py, { bg: T.card, color: T.accent, size: 19, h: 36, padX: 17 }) + 10;
            });
            y = py + 78;

            // ---------- 9. 潜水围观团（可选） ----------
            const lurkers = (data.silent_members_preview || []).slice(0, 12);
            if (lurkers.length) {
                y = sectionHead(y, '08', `潜水围观团 · ${fmt(data.silent_count)} 人`, '随机抽样展示未发言群友头像');
                const lCols = 6, lW = (cw - (lCols - 1) * 16) / lCols;
                lurkers.forEach((s, i) => {
                    const x = margin + (i % lCols) * (lW + 16);
                    const cy = y + Math.floor(i / lCols) * 132;
                    fillBox(ctx, x, cy, lW, 122, 20, T.card, T, false);
                    const p = personFor(s, meta, i);
                    drawAvatarCircle(ctx, p, x + lW / 2, cy + 44, 28, images, T);
                    text(ctx, p.name, x + lW / 2, cy + 98, { size: 15, color: T.title, align: 'center', baseline: 'middle', maxWidth: lW - 12 });
                });
                y += Math.ceil(lurkers.length / lCols) * 132 + 12;
                text(ctx, '注：名单来自当前群成员快照与期内发言 wxid 差集，期间退群/入群成员会有少量出入，仅供娱乐。', margin + 4, y, { size: 16, color: T.muted, baseline: 'middle', maxWidth: cw });
                y += 48;
            }

            // ---------- 10. 页脚口径小字 ----------
            ctx.strokeStyle = T.divider;
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(margin, y);
            ctx.lineTo(W - margin, y);
            ctx.stroke();
            y += 30;
            const notes = [
                ...(gi.is_merged ? [`合并群聊（${mergedGroupCount(data)} 个，并列统计、不分主副）：${mergedGroupNames(data).join('、')}`] : []),
                ...(gi.is_merged ? [`合并口径：${data.caliber_notes?.merge || `由 ${Number(gi.merged_count || (gi.merged_groups || []).length || 2)} 个群合并统计（当作一个虚拟群），同一微信/QQ 好友跨群按同一人合并。`}`] : []),
                `字数与句长口径：${data.caliber_notes?.words || '仅统计文本/引用/转发字符（含标点），图片表情计0。'}`,
                `昵称口径：${data.caliber_notes?.names || '群名片（群昵称）> 群内显示名 > 微信/QQ昵称。'}`,
                `时段口径：${data.caliber_notes?.night || '深夜 23:00-06:00，早起 06:00-09:00。'}`
            ];
            notes.forEach(line => {
                const lines = wrapTextLines(ctx, line, cw, 17);
                lines.slice(0, 2).forEach(l => {
                    text(ctx, l, margin, y, { size: 17, color: T.muted, baseline: 'middle', maxWidth: cw });
                    y += 28;
                });
            });
            y += 14;
            const posterFootLabel = `${groupFootName(data)} · ${meta.rangeLabel} · ${gi.is_merged ? '群聊合并年度报告' : '群聊年度报告'}`;
            let posterFootSize = 19;
            const posterFootMaxW = cw - 260;
            while (posterFootSize > 11 && textWidth(ctx, posterFootLabel, posterFootSize, 700) > posterFootMaxW) posterFootSize -= 0.5;
            text(ctx, posterFootLabel, margin, y, { size: posterFootSize, weight: 700, color: T.sub, baseline: 'middle', maxWidth: posterFootMaxW });
            text(ctx, 'Chat Insight 生成', W - margin, y, { size: 19, color: T.muted, align: 'right', baseline: 'middle' });
            const finalH = Math.min(scratchH, Math.ceil(y + 40));

            const out = document.createElement('canvas');
            out.width = W;
            out.height = finalH;
            out.getContext('2d').drawImage(scratch, 0, 0, W, finalH, 0, 0, W, finalH);
            scratch.width = 1;
            scratch.height = 1;
            images = new Map();
            return out;
        }

        // ==================== 发群专用：5 张长图（编辑杂志年鉴风，完整覆盖群报告，不含个人专属板块） ====================
        function cleanNamesNote(raw, platform) {
            const fallback = platform === 'qq'
                ? '昵称优先级为 QQ 群名片、QQ 原昵称、群内显示名；全程不使用好友备注，本人同样显示群内昵称。'
                : '昵称优先级为当前群名片、微信原昵称、群内显示名；全程不使用好友备注，本人同样显示群内昵称。';
            const s = String(raw || '').trim();
            if (!s) return fallback;
            // 历史报告里的昵称口径可能夹带英文字段名（如 sendMemberName / remark），统一清洗，避免断词
            const cleaned = s
                .replace(/[（(][^）)]*[a-zA-Z_][^）)]*[）)]/g, '')
                .replace(/[a-zA-Z_]{3,}/g, '')
                .replace(/[（(]\s*[）)]/g, '')
                .replace(/[＞>]\s*/g, '、')
                .replace(/、+/g, '、')
                .replace(/优先级：?\s*/g, '优先级为 ')
                .replace(/\s{2,}/g, ' ');
            if (/[a-zA-Z]/.test(cleaned)) return fallback;
            return cleaned;
        }
        async function renderPages(data, T, meta) {
            const gi = data.group_info || {};
            const bs = data.basic_stats || {};
            const ta = data.time_analysis || {};
            const mr = data.member_rankings || {};
            const hl = data.highlights || {};
            const mvp = data.monthly_mvp || [];
            const W = 1080, M = 72, CW = W - M * 2;
            const urls = collectPosterUrls(data, meta);
            images = await TK.loadImageMap(urls, 6000);

            const totalPages = 5;
            const pages = [];
            const nf = n => String(n).padStart(2, '0');
            const strip = s => (TK.stripEmoji ? TK.stripEmoji(s) : String(s || ''));
            const origLabel = gi.platform === 'qq' ? 'QQ 昵称：' : '微信昵称：';
            const mergedN = gi.is_merged ? (Number(gi.merged_count || (gi.merged_groups || []).length || 2)) : 0;
            const scopeGroupWord = mergedN ? `合并的 ${mergedN} 个群` : '本群';
            const paperColor = (Array.isArray(T.bg) ? T.bg[0] : T.bg) || '#f7f4ee';

            function hairline(ctx, x1, x2, y, color, lw = 1) {
                if (TK.drawHairline) { TK.drawHairline(ctx, T, x1, x2, y, color, lw); return; }
                ctx.save();
                ctx.strokeStyle = color || T.divider;
                ctx.lineWidth = lw;
                ctx.beginPath(); ctx.moveTo(x1, y); ctx.lineTo(x2, y); ctx.stroke();
                ctx.restore();
            }
            function vline(ctx, x, y1, y2, color) {
                ctx.save();
                ctx.strokeStyle = color || T.divider;
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(Math.round(x) + 0.5, y1);
                ctx.lineTo(Math.round(x) + 0.5, y2);
                ctx.stroke();
                ctx.restore();
            }
            function para(ctx, str, x, yBaseline, maxWidth, size, lineHeight, color, maxLines = 6, weight = 400) {
                const lines = wrapTextLines(ctx, str, maxWidth, size, weight).slice(0, maxLines);
                lines.forEach((line, i) => {
                    text(ctx, line, x, yBaseline + i * lineHeight, { size, weight, color, baseline: 'alphabetic', maxWidth });
                });
                return yBaseline + lines.length * lineHeight;
            }
            function pageHeader(ctx, no, title, sub) {
                ctx.save();
                ctx.fillStyle = T.accent;
                ctx.fillRect(M, 51, 24, 3);
                ctx.restore();
                text(ctx, gi.is_merged ? '群聊合并年度报告' : '群聊年度报告', M + 36, 53, { size: 13.5, weight: 500, color: T.accent, baseline: 'middle', tracking: 3 });
                text(ctx, `${nf(no)} / ${nf(totalPages)}`, W - M, 53, { size: 15, weight: 500, color: T.muted, align: 'right', baseline: 'middle', serif: true, tracking: 1.2 });
                text(ctx, strip(title), M, 134, { size: 44, weight: 600, color: T.title, baseline: 'alphabetic', serif: true, tracking: 0.8, maxWidth: CW });
                if (sub) text(ctx, strip(sub), M, 178, { size: 18, color: T.sub, baseline: 'alphabetic', maxWidth: CW });
                hairline(ctx, M, W - M, 210, T.divider, 1);
            }
            // 开放式章节标题：序号 + 衬线标题 + 右侧注释 + 细横线（不使用圆角卡片框）
            function sec(ctx, y, idx, title, note) {
                const tx = M + (idx ? 38 : 0);
                if (idx) text(ctx, idx, M, y + 20, { size: 16, weight: 600, color: T.accent, baseline: 'middle', serif: true, tracking: 1 });
                text(ctx, strip(title), tx, y + 20, { size: 26, weight: 600, color: T.title, baseline: 'middle', serif: true, tracking: 0.4, maxWidth: CW - (idx ? 38 : 0) - (note ? 330 : 0) });
                if (note) text(ctx, strip(note), W - M, y + 21, { size: 14, color: T.muted, align: 'right', baseline: 'middle', maxWidth: 330 });
                hairline(ctx, M, W - M, y + 50, T.divider, 1);
                return y + 74;
            }
            function startFlow() {
                const c = document.createElement('canvas');
                c.width = W;
                c.height = 18000;
                const ctx = c.getContext('2d');
                drawBackground(ctx, T, W, c.height, 1);
                return { canvas: c, ctx };
            }
            function finishFlow(flow, no, scope, contentEndY) {
                const scopeLines = wrapTextLines(flow.ctx, scope, CW, 13.5, 400).slice(0, 2);
                const footerH = 136 + (scopeLines.length - 1) * 22;
                const H = Math.max(960, Math.ceil(contentEndY + footerH));
                const ctx = flow.ctx;
                // 重新铺底色（内容区域外保持纯净纸面）
                ctx.save();
                ctx.fillStyle = paperColor;
                ctx.fillRect(0, contentEndY, W, H - contentEndY);
                ctx.restore();
                const yLine = H - 118;
                hairline(ctx, M, W - M, yLine, T.divider, 1);
                scopeLines.forEach((l, i) => {
                    text(ctx, l, M, H - 92 + i * 22, { size: 13.5, color: T.muted, baseline: 'middle', maxWidth: CW });
                });
                const footY = H - 36;
                const pageFootLabel = `${groupFootName(data)}  ·  ${meta.rangeLabel}`;
                const pageFootMaxW = CW - 180;
                let pageFootSize = 14.5;
                while (pageFootSize > 9 && textWidth(ctx, pageFootLabel, pageFootSize, 400) > pageFootMaxW) pageFootSize -= 0.5;
                text(ctx, pageFootLabel, M, footY, { size: pageFootSize, color: T.sub, baseline: 'middle', maxWidth: pageFootMaxW });
                text(ctx, `${nf(no)} / ${nf(totalPages)}`, W - M, footY, { size: 15, weight: 500, color: T.sub, align: 'right', baseline: 'middle', serif: true, tracking: 1 });
                const out = document.createElement('canvas');
                out.width = W;
                out.height = H;
                out.getContext('2d').drawImage(flow.canvas, 0, 0, W, H, 0, 0, W, H);
                flow.canvas.width = 1;
                flow.canvas.height = 1;
                pages.push(out);
            }

            // 细线排行榜（支持双栏，完整入榜名单，宽行距，细线分隔）
            function drawRankBoard(ctx, y, b) {
                const list = (b.list || []).slice(0, 50);
                const n = list.length;
                const note = b.note || `${b.sub} · 单位：${b.unitLabel || b.unit || ''}`;
                let y0 = sec(ctx, y, b.idx || '', b.title, note);
                if (!n) {
                    text(ctx, '暂无数据', M + CW / 2, y0 + 40, { size: 18, color: T.muted, align: 'center', baseline: 'middle' });
                    return y0 + 80 + 42;
                }
                const twoCol = n > 10;
                const rowsPerCol = twoCol ? Math.ceil(n / 2) : n;
                const colGap = 44;
                const colW = twoCol ? (CW - colGap) / 2 : CW;
                const rowH = 68;

                list.forEach((it, i) => {
                    const col = twoCol ? Math.floor(i / rowsPerCol) : 0;
                    const row = twoCol ? i % rowsPerCol : i;
                    const x = M + col * (colW + colGap);
                    const ry = y0 + row * rowH;
                    const cy = ry + rowH / 2;
                    hairline(ctx, x, x + colW, ry + rowH, T.cardBorder, 1);

                    text(ctx, nf(i + 1), x + 14, cy, { size: 19, weight: 500, color: i < 3 ? T.accent : T.muted, align: 'center', baseline: 'middle', serif: true });
                    const pf = personFor(it, meta, i);
                    drawAvatarCircle(ctx, pf, x + 50, cy, 19, images, T);

                    const valStr = fmt(it.value);
                    const vw = textWidth(ctx, valStr, 20, 500, false, true);
                    const valX = x + colW;
                    const nameX = x + 80;
                    const nameMax = Math.max(64, valX - vw - 16 - nameX);
                    text(ctx, pf.name, nameX, cy - 11, { size: 18.5, weight: 500, color: T.title, baseline: 'middle', maxWidth: nameMax });
                    const subTxt = it.wechat_name ? `${origLabel}${it.wechat_name}` : itemSubLabel(it);
                    text(ctx, subTxt, nameX, cy + 15, { size: 12.5, color: T.muted, baseline: 'middle', maxWidth: nameMax });

                    text(ctx, valStr, valX, cy, { size: 20, weight: 500, color: i < 3 ? T.accent : T.title, align: 'right', baseline: 'middle', serif: true });
                });
                const endY = y0 + rowsPerCol * rowH;
                hairline(ctx, M, M + colW, y0, T.divider, 1);
                if (twoCol) hairline(ctx, M + colW + colGap, W - M, y0, T.divider, 1);
                hairline(ctx, M, M + colW, endY, T.divider, 1);
                if (twoCol) hairline(ctx, M + colW + colGap, W - M, endY, T.divider, 1);
                return endY + 46;
            }

            // 细线分栏数字网格（无圆角卡片、无 emoji）
            function metricGrid(ctx, y, items, cols, cellH) {
                const rows = Math.ceil(items.length / cols);
                const cellW = CW / cols;
                for (let r = 1; r < rows; r++) hairline(ctx, M, W - M, y + r * cellH, T.divider, 1);
                for (let c = 1; c < cols; c++) vline(ctx, M + c * cellW, y + 14, y + rows * cellH - 14, T.divider);
                items.forEach((it, i) => {
                    const col = i % cols, row = Math.floor(i / cols);
                    const x = M + col * cellW + (col > 0 ? 22 : 2);
                    const cw = cellW - (col > 0 ? 34 : 12);
                    const top = y + row * cellH;
                    text(ctx, it.label, x, top + 28, { size: 15.5, weight: 500, color: T.sub, baseline: 'middle', maxWidth: cw });
                    text(ctx, it.val, x - 1, top + 68, { size: it.valSize || 36, weight: 500, color: it.color || T.title, baseline: 'middle', serif: true, maxWidth: cw });
                    wrapTextLines(ctx, it.sub, cw, 13, 400).slice(0, 2).forEach((ln, li) => {
                        text(ctx, ln, x, top + 104 + li * 20, { size: 13, color: T.muted, baseline: 'middle', maxWidth: cw });
                    });
                });
                hairline(ctx, M, W - M, y + rows * cellH, T.divider, 1);
                return y + rows * cellH;
            }

            // 编辑风热力日历（主题色阶 + 细刻度）
            function drawEditorialHeatmap(ctx, T, dailyMap, x, yTop, w, meta) {
                const start = new Date(meta.start.getTime());
                start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
                const end = new Date(meta.end.getTime());
                const totalDays = Math.min(400, Math.max(1, Math.round((end - start) / 86400000) + 1));
                const weeks = Math.ceil(totalDays / 7);
                const gap = weeks >= 45 ? 4 : 5;
                const cell = Math.max(8, Math.min(20, Math.floor((w - (weeks - 1) * gap - 26) / weeks)));
                const gridW = weeks * (cell + gap) - gap;
                const x0 = x + 26 + Math.max(0, (w - 26 - gridW) / 2);
                const y0 = yTop + 28;
                const vals = Object.values(dailyMap || {}).map(v => Number(v) || 0).filter(v => v > 0).sort((a, b) => a - b);
                const maxV = vals.length ? vals[vals.length - 1] : 1;
                const q = p => vals[Math.min(vals.length - 1, Math.floor(vals.length * p))] || maxV;
                const th = [q(0.2), q(0.45), q(0.7), q(0.88)];
                const levelFor = v => {
                    if (!v) return 0;
                    if (v <= th[0]) return 1;
                    if (v <= th[1]) return 2;
                    if (v <= th[2]) return 3;
                    if (v <= th[3]) return 4;
                    return 5;
                };
                ['一', '', '三', '', '五', '', '日'].forEach((lbl, r) => {
                    if (lbl) text(ctx, lbl, x0 - 10, y0 + r * (cell + gap) + cell / 2, { size: 12.5, color: T.muted, align: 'right', baseline: 'middle' });
                });
                const monthMarks = [];
                let lastMonth = -1;
                for (let c = 0; c < weeks; c++) {
                    for (let r = 0; r < 7; r++) {
                        const idx = c * 7 + r;
                        const d = new Date(start.getTime() + idx * 86400000);
                        if (d < meta.start || d > end) continue;
                        if (d.getMonth() + 1 !== lastMonth) {
                            monthMarks.push({ c, label: `${d.getMonth() + 1}月` });
                            lastMonth = d.getMonth() + 1;
                        }
                        const iso = `${d.getFullYear()}-${nf(d.getMonth() + 1)}-${nf(d.getDate())}`;
                        const v = Number(dailyMap?.[iso] || 0);
                        fillBox(ctx, x0 + c * (cell + gap), y0 + r * (cell + gap), cell, cell, 2, T.heat[levelFor(v)], null, false);
                    }
                }
                monthMarks.forEach(m => {
                    text(ctx, m.label, x0 + m.c * (cell + gap), y0 - 14, { size: 13, weight: 500, color: T.sub, baseline: 'middle' });
                });
                return { bottom: y0 + 7 * (cell + gap) - gap, x0, gridW };
            }

            // ---------- 第 1 张：封面与全群核心数据 ----------
            {
                const f = startFlow();
                const ctx = f.ctx;
                ctx.save();
                ctx.fillStyle = T.accent;
                ctx.fillRect(M, 50, 24, 3);
                ctx.restore();
                text(ctx, gi.is_merged ? `群聊合并年度报告（${Number(gi.merged_count || (gi.merged_groups || []).length || 2)} 个群）` : '群聊年度报告', M + 36, 52, { size: 13.5, weight: 600, color: T.accent, baseline: 'middle', tracking: 3.5 });
                text(ctx, meta.rangeLabel, W - M, 52, { size: 14, color: T.muted, align: 'right', baseline: 'middle', tracking: 0.5 });
                ctx.save();
                ctx.fillStyle = T.title;
                ctx.fillRect(M, 76, CW, 2.5);
                ctx.restore();
                hairline(ctx, M, W - M, 84, T.divider, 1);

                // 群头像 + 群名（衬线大字）：合并报告完整列出所有群聊名，自动缩字号并换行，不加「等」
                const gAv = meta.privacy === 'mask' ? '' : (gi.avatar_url || '');
                drawAvatarCircle(ctx, { name: gi.name, avatar: gAv, avatarChar: (gi.name || '群').slice(0, 1), color: T.accent }, M + 50, 170, 48, images, T, null);
                const nx = M + 122;
                const nameW = W - M - nx;
                const wrapSerifTitle = (str, size) => {
                    const out = [];
                    let line = '';
                    for (const ch of String(str || '')) {
                        const test = line + ch;
                        if (line && textWidth(ctx, test, size, 600, false, true) > nameW) { out.push(line); line = ch; }
                        else line = test;
                    }
                    if (line) out.push(line);
                    return out.length ? out : [''];
                };
                const titleText = groupDisplayName(data);
                let nameSize = 42, nameLH = 56;
                let nameLines = wrapSerifTitle(titleText, nameSize);
                if (gi.is_merged) {
                    // 先尝试 2 行内完整显示，逐步缩小字号；仍超 2 行则允许自然换行
                    while (nameSize > 24 && nameLines.length > 2) {
                        nameSize -= 2;
                        nameLH = Math.round(nameSize * 1.32);
                        nameLines = wrapSerifTitle(titleText, nameSize);
                    }
                    if (nameLines.length > 2) {
                        nameSize = 24;
                        nameLH = 32;
                        nameLines = wrapSerifTitle(titleText, nameSize);
                    }
                } else {
                    nameLines = nameLines.slice(0, 2);
                }
                nameLines.forEach((ln, i) => {
                    text(ctx, ln, nx - 2, 162 + i * nameLH, { size: nameSize, weight: 600, color: T.title, baseline: 'middle', serif: true, maxWidth: nameW });
                });
                const memberLabel = (gi.member_count && !gi.member_count_estimated) ? `${fmt(gi.member_count)} 名成员` : '';
                const speakerLabel = `${fmt(bs.speaker_count || gi.active_speakers || 0)} 人发言`;
                const infoY = 162 + (nameLines.length - 1) * nameLH + 48;
                text(ctx, `${gi.platform === 'qq' ? 'QQ 群聊' : '微信群聊'}${gi.is_merged ? ` · 合并 ${mergedGroupCount(data)} 个群（并列统计、不分主副）` : ''}${memberLabel ? ' · ' + memberLabel : ''} · 期内 ${speakerLabel}`, nx, infoY, { size: 15.5, color: T.sub, baseline: 'middle', maxWidth: nameW });
                let y = Math.max(170 + 48, infoY + 14) + 34;
                hairline(ctx, M, W - M, y, T.divider, 1);
                y += 34;

                // 年度主数字与导语
                text(ctx, '报告期内，群友一共留下了', M, y, { size: 19, color: T.sub, baseline: 'middle' });
                const totalStr = fmt(bs.total_messages);
                text(ctx, totalStr, M - 2, y + 108, { size: 114, weight: 500, color: T.accent, baseline: 'alphabetic', serif: true, tracking: 0.5 });
                const tw = textWidth(ctx, totalStr, 114, 500, false, true, 0.5);
                text(ctx, '条正常消息', M + tw + 18, y + 108, { size: 25, weight: 500, color: T.title, baseline: 'alphabetic', serif: true });

                const pd0 = (hl.peak_days || [])[0] || {};
                const fmtDateCn = (ds) => { const m = String(ds || '').match(/^\d{4}-(\d{2})-(\d{2})/); return m ? `${Number(m[1])}月${Number(m[2])}日` : String(ds || ''); };
                const lead = `在 ${fmt(bs.range_days || meta.rangeDays || 0)} 天的统计期里，群里有 ${fmt(bs.active_days)} 天亮起过对话框（${bs.active_day_ratio}%）。大家累计写下约 ${wanText(bs.total_words)} 个字${pd0.date ? `；最沸腾的一天是 ${fmtDateCn(pd0.date)}，单日发出 ${fmt(pd0.count)} 条消息` : ''}。`;
                y = para(ctx, lead, M, y + 162, CW, 18.5, 33, T.text, 3) + 34;

                y = sec(ctx, y, '01', '全群核心数据', '与网页版群报告指标一致');
                const coreCards = [
                    { label: '群内总消息', val: fmt(bs.total_messages), sub: `系统提示另计 ${fmt(bs.system_count)} 条`, color: T.accent },
                    { label: '全群聊天字数', val: wanText(bs.total_words), sub: '仅文本/引用/转发字符', color: T.accent2 },
                    { label: '发言群友数', val: fmt(bs.speaker_count), sub: '期内去重发言人数', color: T.palette[2] },
                    { label: '活跃天数', val: `${fmt(bs.active_days)} 天`, sub: `占报告期 ${bs.active_day_ratio}%`, color: T.palette[3] },
                    { label: '活跃日均消息', val: fmt(bs.avg_per_day), sub: `自然日均 ${fmt(bs.avg_per_calendar_day)} 条` },
                    { label: '深夜发言占比', val: `${bs.night_ratio_pct}%`, sub: `23–06 点共 ${wanText(bs.night_count)} 条` },
                    { label: '图片与表情占比', val: `${bs.sticker_ratio_pct}%`, sub: `合计 ${wanText(bs.sticker_count)} 条` },
                    { label: 'Top10 集中度', val: `${bs.top10_share}%`, sub: `第 1 名占 ${bs.top1_share}%` }
                ];
                y = metricGrid(ctx, y, coreCards, 4, 132) + 46;

                y = sec(ctx, y, '02', '群聊年鉴小档案', '统计范围与口径速查');
                const notes = [
                    ...(gi.is_merged ? [['合并群聊', `共 ${mergedGroupCount(data)} 个（并列统计、不分主副）：${mergedGroupNames(data).join('、')}`]] : []),
                    ...(gi.is_merged ? [['合并口径', data.caliber_notes?.merge || `由 ${Number(gi.merged_count || (gi.merged_groups || []).length || 2)} 个群合并统计（当作一个虚拟群），同一微信/QQ 好友跨群按同一人合并`]] : []),
                    ['统计区间', `${meta.startStr} 至 ${meta.endStr}（本地自然时间）`],
                    ['发言规模', `期内共 ${fmt(bs.speaker_count)} 位群友发言，累计 ${fmt(bs.total_messages)} 条正常消息；前 5 名群友占全群 ${bs.top5_share}%`],
                    ['昵称口径', cleanNamesNote(data.caliber_notes?.names, gi.platform)],
                    ['字数口径', data.caliber_notes?.words || '仅统计文本/引用回复/转发字符（含标点），图片、表情、语音计 0'],
                    ['时段口径', data.caliber_notes?.night || '深夜 23:00–06:00，早起 06:00–09:00；连发按相邻间隔 ≤10 分钟计算']
                ];
                notes.forEach(([k, v], i) => {
                    const ry = y;
                    const vLines = wrapTextLines(ctx, v, CW - 156, 15.5, 400);
                    const rowH = Math.max(54, 24 + vLines.length * 26);
                    text(ctx, k, M, ry + rowH / 2, { size: 14.5, weight: 500, color: T.sub, baseline: 'middle' });
                    vLines.forEach((ln, li) => {
                        const firstY = ry + rowH / 2 - ((vLines.length - 1) * 26) / 2;
                        text(ctx, ln, M + 132, firstY + li * 26, { size: 15.5, color: T.text, baseline: 'middle', maxWidth: CW - 156 });
                    });
                    hairline(ctx, M, W - M, ry + rowH, T.cardBorder, 1);
                    y = ry + rowH;
                });

                finishFlow(f, 1, `口径：仅统计${scopeGroupWord}所选时段内的正常聊天消息（不含系统提示，系统提示 ${fmt(bs.system_count)} 条另计）${mergedN ? '；同一微信/QQ 好友跨群按同一人合并统计' : ''}；本报告面向全群，不含任何个人专属板块`, y);
            }

            // ---------- 第 2 张：群友荣耀榜（上） ----------
            {
                const f = startFlow();
                const ctx = f.ctx;
                pageHeader(ctx, 2, '群友荣耀榜（上）', '发言、码字、全勤与深夜守夜 —— 完整入榜名单，群昵称优先');
                let y = 246;
                const boards = [
                    { idx: '01', title: '发言条数榜', sub: '按正常消息条数排行', list: mr.by_messages, unit: '条', unitLabel: '条' },
                    { idx: '02', title: '码字字数榜', sub: '文本/引用/转发字符合计', list: mr.by_words, unit: '字', unitLabel: '字' },
                    { idx: '03', title: '全勤签到榜', sub: '期内发言自然日最多', list: mr.by_active_days, unit: '天', unitLabel: '天' },
                    { idx: '04', title: '深夜守夜榜', sub: '23:00–06:00 发言条数', list: mr.by_night, unit: '条', unitLabel: '条' }
                ];
                boards.forEach(b => { y = drawRankBoard(ctx, y, b); });
                finishFlow(f, 2, `口径：仅${scopeGroupWord}正常聊天消息排行（不含系统提示）${mergedN ? '，跨群同一人合并累计' : ''}；昵称优先群名片/群昵称，其次 QQ/微信原昵称（不用好友备注）；字数含标点`, y - 20);
            }

            // ---------- 第 3 张：群友荣耀榜（下）+ 每月话事人 ----------
            {
                const f = startFlow();
                const ctx = f.ctx;
                pageHeader(ctx, 3, '群友荣耀榜（下）· 每月话事人', '早起、连发、斗图，以及 12 个月里撑起话题的人');
                let y = 246;
                const boards = [
                    { idx: '01', title: '早起卷王榜', sub: '06:00–09:00 发言条数', list: mr.by_morning, unit: '条', unitLabel: '条' },
                    { idx: '02', title: '连发机关枪榜', sub: '相邻间隔 ≤10 分钟的最大连发条数', list: mr.by_burst, unit: '条', unitLabel: '条' },
                    { idx: '03', title: '斗图达人榜', sub: '图片与表情包合计', list: mr.sticker_top, unit: '张', unitLabel: '张' }
                ];
                boards.forEach(b => { y = drawRankBoard(ctx, y, b); });

                y = sec(ctx, y, '04', '每月话事人', '当月发言条数第一 · 占比为当月条数÷全群当月条数');
                if (mvp.length) {
                    const cols = 4, rows = Math.ceil(mvp.length / cols);
                    const cw4 = CW / cols, ch = 154;
                    for (let r = 0; r < rows; r++) hairline(ctx, M, W - M, y + r * ch, T.divider, 1);
                    hairline(ctx, M, W - M, y + rows * ch, T.divider, 1);
                    for (let c = 1; c < cols; c++) vline(ctx, M + c * cw4, y + 12, y + rows * ch - 12, T.divider);
                    mvp.forEach((m, i) => {
                        const x = M + (i % cols) * cw4 + 20;
                        const cy = y + Math.floor(i / cols) * ch;
                        const mLabel = m.month ? `${Number(String(m.month).slice(5, 7))} 月` : (m.label || '');
                        text(ctx, mLabel, x, cy + 28, { size: 14, weight: 500, color: T.accent, baseline: 'middle', tracking: 1.5 });
                        const pf = personFor(m, meta, i);
                        drawAvatarCircle(ctx, pf, x + 18, cy + 72, 17, images, T);
                        text(ctx, pf.name, x + 42, cy + 72, { size: 19, weight: 600, color: T.title, baseline: 'middle', serif: true, maxWidth: cw4 - 76 });
                        text(ctx, `${fmt(m.count)} 条 · 占 ${m.share_pct}%`, x, cy + 118, { size: 13, color: T.muted, baseline: 'middle', maxWidth: cw4 - 34, numeric: true });
                    });
                    y += rows * ch;
                } else {
                    text(ctx, '暂无月度话事人数据', W / 2, y + 60, { size: 18, color: T.muted, align: 'center', baseline: 'middle' });
                    y += 120;
                }
                finishFlow(f, 3, '口径：早起为 06:00–09:00；连发为同一人相邻两条发言间隔 ≤10 分钟的最大连续条数；斗图为图片+表情条数；每月话事人取自然月发言第一', y + 6);
            }

            // ---------- 第 4 张：时间节奏 · 消息类型分布（已修复对应关系）· 热力日历 · 高光时刻 ----------
            {
                const f = startFlow();
                const ctx = f.ctx;
                pageHeader(ctx, 4, '群聊时间节奏与高光时刻', '24 小时、星期、消息类型、逐月趋势、热力日历与最沸腾的瞬间');
                let y = 246;
                const halfW = (CW - 36) / 2;

                // 01 24小时 + 星期（开放双栏）
                y = sec(ctx, y, '01', '全群作息与星期节奏', '按本地时间汇总正常消息');
                text(ctx, '24 小时分布', M, y + 16, { size: 18, weight: 600, color: T.title, baseline: 'middle', serif: true });
                const hourly = Array.isArray(ta.hourly_distribution) && ta.hourly_distribution.length === 24 ? ta.hourly_distribution : new Array(24).fill(0);
                let peakH = 0;
                hourly.forEach((v, i) => { if (v > hourly[peakH]) peakH = i; });
                text(ctx, `高峰 ${nf(peakH)}:00`, M + halfW, y + 16, { size: 13.5, weight: 500, color: T.accent, align: 'right', baseline: 'middle' });

                const x2 = M + halfW + 36;
                text(ctx, '星期分布', x2, y + 16, { size: 18, weight: 600, color: T.title, baseline: 'middle', serif: true });
                const weekdays = (ta.weekday_distribution || []).slice(0, 7);
                const wdArr = weekdays.length === 7 && typeof weekdays[0] === 'number' ? weekdays : (() => {
                    const m = { '周一': 0, '周二': 1, '周三': 2, '周四': 3, '周五': 4, '周六': 5, '周日': 6 };
                    const arr = new Array(7).fill(0);
                    (ta.weekday_distribution || []).forEach(w => { if (w && w.weekday in m) arr[m[w.weekday]] = Number(w.count) || 0; });
                    return arr;
                })();

                drawLineArea(ctx, hourly, { x: M - 6, y: y + 28, w: halfW + 12, h: 276 }, T.accentStrong, T, { padL: 52, padR: 14, padT: 22, padB: 34 });
                drawBarsVertical(ctx, ['周一', '周二', '周三', '周四', '周五', '周六', '周日'], wdArr, { x: x2 - 6, y: y + 28, w: halfW + 12, h: 276 }, T, { labelSize: 13.5, maxBar: 28, padT: 22, padB: 34 });
                vline(ctx, M + halfW + 18, y + 10, y + 308, T.divider);
                hairline(ctx, M, W - M, y + 322, T.divider, 1);
                y += 322 + 44;

                // 02 消息类型分布 —— 圆环与图例同数组、同配色函数，总数与图例加总严格一致
                y = sec(ctx, y, '02', '消息类型分布', '正常聊天消息按类型归并统计 · 与网页饼图一致');
                const { items: typePairs, total: totalType } = TK.buildTypeBreakdown(bs.type_distribution || {}, 10);
                const typeSum = typePairs.reduce((s, p) => s + p[1], 0);
                const blockTop = y;
                const donutH = 304;
                const dcx = M + 148, dcy = blockTop + 154, rOut = 114, rIn = 74;
                let a0 = -Math.PI / 2;
                typePairs.forEach(([lbl, v], i) => {
                    const span = (v / totalType) * Math.PI * 2;
                    if (span <= 0) return;
                    const a1 = a0 + span;
                    const padAngle = Math.min(0.012, span * 0.18);
                    const startA = a0 + padAngle / 2;
                    const endA = a1 - padAngle / 2;
                    if (endA > startA) {
                        ctx.save();
                        ctx.beginPath();
                        ctx.arc(dcx, dcy, rOut, startA, endA, false);
                        ctx.arc(dcx, dcy, rIn, endA, startA, true);
                        ctx.closePath();
                        ctx.fillStyle = TK.typeColor(i, lbl);
                        ctx.fill();
                        ctx.restore();
                    }
                    a0 = a1;
                });
                text(ctx, fmt(totalType), dcx, dcy - 10, { size: 28, weight: 500, color: T.title, align: 'center', baseline: 'middle', serif: true });
                text(ctx, '条正常消息', dcx, dcy + 22, { size: 13.5, color: T.muted, align: 'center', baseline: 'middle' });

                const legCols = 2;
                const legX = M + 316;
                const legAreaW = W - M - legX;
                const legColW = (legAreaW - 22) / legCols;
                const legRowH = 48;
                const legTop = dcy - ((Math.ceil(typePairs.length / legCols) - 1) * legRowH) / 2;
                typePairs.forEach(([lbl, v], i) => {
                    const lx = legX + (i % legCols) * (legColW + 22);
                    const ly = legTop + Math.floor(i / legCols) * legRowH;
                    const col = TK.typeColor(i, lbl);
                    fillBox(ctx, lx, ly - 6, 12, 12, 2, col, null, false);
                    text(ctx, lbl, lx + 22, ly, { size: 16, weight: 500, color: T.title, baseline: 'middle', maxWidth: legColW - 160 });
                    text(ctx, fmt(v), lx + legColW - 78, ly, { size: 13.5, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
                    text(ctx, `${(v / totalType * 100).toFixed(1)}%`, lx + legColW, ly, { size: 16, weight: 500, color: T.title, align: 'right', baseline: 'middle', serif: true });
                });
                text(ctx, `占比分母 = 全部正常消息合计 ${fmt(typeSum)} 条（与圆环中心数字一致；不含系统提示 ${fmt(bs.system_count)} 条）`, M, blockTop + donutH + 22, { size: 13.5, color: T.muted, baseline: 'middle', maxWidth: CW });
                hairline(ctx, M, W - M, blockTop + donutH + 48, T.divider, 1);
                y = blockTop + donutH + 48 + 44;

                // 03 逐月趋势（开放区域）
                y = sec(ctx, y, '03', '逐月消息趋势', '柱状为该月正常消息条数');
                const months = Array.isArray(ta.monthly_distribution) ? ta.monthly_distribution : [];
                const mvals = months.map(m => m.messages || 0);
                let hi = 0;
                mvals.forEach((v, i) => { if (v > mvals[hi]) hi = i; });
                drawBarsVertical(ctx, months.map(m => `${Number(String(m.month || '').slice(5, 7)) || 0}月`), mvals, { x: M, y: y, w: CW, h: 296 }, T, { showValues: true, valueSize: 14, labelSize: 15, maxBar: 40, highlightIdx: hi, padT: 36, padB: 40 });
                y += 296 + 44;

                // 04 热力日历
                y = sec(ctx, y, '04', '全群聊天热力日历', `最沸腾 ${hl.peak_days?.[0]?.date || '-'}（${fmt(hl.peak_days?.[0]?.count || 0)} 条） · 最长连聊 ${fmt(hl.longest_streak?.days || 0)} 天`);
                const hm = drawEditorialHeatmap(ctx, T, ta.daily_distribution || {}, M, y, CW, meta);
                const legY = hm.bottom + 30;
                text(ctx, '颜色越深表示当天消息越多', M, legY, { size: 13.5, color: T.muted, baseline: 'middle' });
                text(ctx, '少', W - M - 174, legY, { size: 13, color: T.muted, align: 'right', baseline: 'middle' });
                for (let i = 0; i < 6; i++) fillBox(ctx, W - M - 160 + i * 24, legY - 7, 16, 14, 2, T.heat[i], null, false);
                text(ctx, '多', W - M, legY, { size: 13, color: T.muted, align: 'right', baseline: 'middle' });
                y = legY + 32;
                hairline(ctx, M, W - M, y, T.divider, 1);
                y += 44;

                // 05 高光时刻（双栏开放 + 底部引言块）
                y = sec(ctx, y, '05', '高光时刻', '最沸腾的几天、最热闹的时段与最长连聊');
                const hlTop = y;
                text(ctx, '单日消息量 Top 5', M, hlTop + 18, { size: 18, weight: 600, color: T.title, baseline: 'middle', serif: true });
                (hl.peak_days || []).slice(0, 5).forEach((d, i) => {
                    const ry = hlTop + 46 + i * 48;
                    const cy = ry + 24;
                    if (i > 0) hairline(ctx, M, M + halfW, ry, T.cardBorder, 1);
                    text(ctx, nf(i + 1), M + 10, cy, { size: 14, color: i === 0 ? T.accent : T.muted, align: 'center', baseline: 'middle', serif: true });
                    text(ctx, d.date, M + 30, cy, { size: 16, color: T.title, baseline: 'middle', numeric: true });
                    text(ctx, `占全期 ${d.share_pct}%`, M + halfW - 108, cy, { size: 13, color: T.muted, align: 'right', baseline: 'middle' });
                    text(ctx, `${fmt(d.count)} 条`, M + halfW, cy, { size: 16.5, weight: 500, color: T.title, align: 'right', baseline: 'middle', serif: true });
                });
                hairline(ctx, M, M + halfW, hlTop + 46 + 5 * 48, T.divider, 1);

                const rx = M + halfW + 36, rw = W - M - rx;
                vline(ctx, M + halfW + 18, hlTop + 4, hlTop + 282, T.divider);
                text(ctx, '全天最热闹小时 Top 3', rx, hlTop + 18, { size: 18, weight: 600, color: T.title, baseline: 'middle', serif: true });
                (hl.peak_hours || []).slice(0, 3).forEach((ph, i) => {
                    const cy = hlTop + 70 + i * 44;
                    text(ctx, ph.label, rx, cy, { size: 19, weight: 500, color: i === 0 ? T.accent : T.title, baseline: 'middle', serif: true });
                    text(ctx, `${fmt(ph.count)} 条 · 占全天 ${ph.share_pct}%`, rx + rw, cy, { size: 13.5, color: T.muted, align: 'right', baseline: 'middle' });
                });
                const stY = hlTop + 228;
                hairline(ctx, rx, rx + rw, stY - 18, T.cardBorder, 1);
                text(ctx, '最长连续不断聊', rx, stY, { size: 15.5, weight: 500, color: T.sub, baseline: 'middle' });
                text(ctx, `${fmt(hl.longest_streak?.days || 0)} 天`, rx + rw, stY, { size: 22, weight: 500, color: T.accent, align: 'right', baseline: 'middle', serif: true });
                text(ctx, `${hl.longest_streak?.start || '-'} 至 ${hl.longest_streak?.end || '-'}`, rx, stY + 26, { size: 13, color: T.muted, baseline: 'middle' });

                y = hlTop + 306;
                const lt = hl.longest_text || {};
                const cleanSnippet = String(lt.snippet || '').replace(/^\[回复\s+[^\s:：\]]{0,80}[:：]\s*/, '').trim();
                if (lt.snippet) {
                    const qLines = wrapTextLines(ctx, `“${cleanSnippet}”`, CW - 36, 16.5, 400).slice(0, 3);
                    const qh = 48 + qLines.length * 31 + 22;
                    fillBox(ctx, M, y, CW, qh, 6, T.card, T, false);
                    ctx.save(); ctx.fillStyle = T.accent; ctx.fillRect(M, y + 18, 3, qh - 36); ctx.restore();
                    text(ctx, `全群最长的一条文字  ·  ${lt.name || '群友'}  ·  ${String(lt.date || '').slice(0, 10)}  ·  ${fmt(lt.length || 0)} 字`, M + 26, y + 30, { size: 14, weight: 500, color: T.accent, baseline: 'middle', maxWidth: CW - 50 });
                    qLines.forEach((ln, i) => {
                        text(ctx, ln, M + 26, y + 72 + i * 31, { size: 16.5, color: T.text, baseline: 'alphabetic', maxWidth: CW - 50 });
                    });
                    y += qh;
                } else {
                    y += 10;
                }
                finishFlow(f, 4, '口径：全群正常聊天消息按本地时间汇总（不含系统提示）；热力日历按自然日；最长文字仅展示前 80 字预览以避免断章取义', y + 8);
            }

            // ---------- 第 5 张：群聊词云 + 潜水围观团 + 统计口径 ----------
            {
                const f = startFlow();
                const ctx = f.ctx;
                const lurkers = (data.silent_members_preview || []).slice(0, 30);
                const hasLurk = lurkers.length > 0;
                pageHeader(ctx, 5, hasLurk ? '群聊词云与潜水围观团' : '群聊词云与年鉴说明', hasLurk ? '大家最爱聊什么，以及那些默默围观的群友' : '大家在群里最爱聊什么（清洗分词后的真实词频）');
                let y = 246;

                y = sec(ctx, y, '01', '全群高频词云', '文本与引用回复清洗分词后的词频');
                const cloudH = hasLurk ? 600 : 760;
                fillBox(ctx, M, y, CW, cloudH, 6, T.card, T, false);
                layoutWordCloud(ctx, data.vocabulary?.keywords || [], { x: M + 28, y: y + 24, w: CW - 56, h: cloudH - 48 }, T);
                y += cloudH + 44;

                if (hasLurk) {
                    y = sec(ctx, y, '02', '潜水围观团', `共 ${fmt(data.silent_count || 0)} 位未发言群友 · 随机展示 ${lurkers.length} 位`);
                    const cols = 6, lw = CW / cols, lh = 112;
                    const rows = Math.ceil(lurkers.length / cols);
                    lurkers.forEach((s, i) => {
                        const x = M + (i % cols) * lw;
                        const cy = y + Math.floor(i / cols) * lh;
                        const pf = personFor(s, meta, i);
                        drawAvatarCircle(ctx, pf, x + lw / 2, cy + 34, 26, images, T);
                        text(ctx, pf.name, x + lw / 2, cy + 86, { size: 14, weight: 500, color: T.title, align: 'center', baseline: 'middle', maxWidth: lw - 12 });
                    });
                    y += rows * lh;
                    hairline(ctx, M, W - M, y, T.divider, 1);
                    y = para(ctx, '注：潜水名单来自当前群成员快照与期内发言记录的差集，统计期内入群或退群会有少量出入，仅供娱乐。', M, y + 28, CW, 14, 24, T.muted, 2) + 34;
                }

                y = sec(ctx, y, hasLurk ? '03' : '02', '统计口径说明', '');
                const notes = [
                    ...(gi.is_merged ? [`合并群聊（${mergedGroupCount(data)} 个，并列统计、不分主副）：${mergedGroupNames(data).join('、')}`] : []),
                    ...(gi.is_merged ? [`合并口径：${data.caliber_notes?.merge || `由 ${Number(gi.merged_count || (gi.merged_groups || []).length || 2)} 个群合并统计（当作一个虚拟群），同一微信/QQ 好友跨群按同一人合并。`}`] : []),
                    `字数口径：${data.caliber_notes?.words || '仅统计文本/引用/转发字符（含标点），图片、表情、语音计 0。'}`,
                    `昵称口径：${cleanNamesNote(data.caliber_notes?.names, gi.platform)}`,
                    `时段口径：${data.caliber_notes?.night || '深夜 23:00–06:00，早起 06:00–09:00；连发为相邻发言间隔 ≤10 分钟。'}`,
                    `词云与抽样口径：词云为分词后的词频次数而非原句条数，文本超约 100 万字符时按均匀抽样统计。`
                ];
                notes.forEach((line, i) => {
                    text(ctx, nf(i + 1), M, y + 2, { size: 14, weight: 600, color: T.accent, baseline: 'middle', serif: true });
                    y = para(ctx, line, M + 36, y + 8, CW - 36, 15, 27, T.sub, 4, 400) + 12;
                });

                finishFlow(f, 5, `口径：仅统计${scopeGroupWord}所选时段内的正常聊天消息（不含系统提示）${mergedN ? '；同一好友跨群按同一人合并' : ''}；群昵称优先，报告面向全群展示，不含个人专属板块`, y);
            }

            images = new Map();
            return pages;
        }

        function itemSubLabel(it) {
            if (it.group_card) return '群名片昵称';
            return it.name_source === '微信昵称' || it.name_source === 'QQ昵称' ? (it.name_source) : '群内显示名';
        }

        return { buildCatalog, renderCard, scopeNote, renderLongPoster, renderPages, collectPosterUrls, isGroupData };
    }

    window.ReportGroupExport = { create };
})();
