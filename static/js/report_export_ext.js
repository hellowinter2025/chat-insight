/*
 * 导出图片中心 · 扩展卡片与双人专属卡片模块
 * 由 report_export_ext.js 在 report_export.js 之前加载，提供：
 * 1. 完整全维度套图目录（覆盖原报告全部榜单、趋势、词云、句长与明细模块）
 * 2. 扩展卡片绘制器（双栏 Top N、平台/收发/周趋势明细、词云 Top10 等）
 * 3. 双人报告专属九图与明细表绘制器
 */
window.ReportExportExt = {
    create(U) {
        const {
            fmt, wanText, shortAxis, parseDate, isoKey, setFont, fitText, rr, fillBox,
            text, textWidth, pill, progressBar, drawBackground, drawFooter, drawStandardHeader,
            drawAvatarCircle, drawLineArea, drawBarsVertical, layoutWordCloud, normalizeTypes, hexAlpha
        } = U;

        const W = 1080;
        const WD_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
        const TYPE_LABELS = {
            text: '文本', image: '图片', voice: '语音', video: '视频', file: '文件', emoji: '表情',
            link: '链接', location: '位置', quote: '引用', reply: '引用回复', chatrecord: '聊天记录',
            hongbao: '红包', miniprogram: '小程序', live: '直播', appmsg: '应用消息',
            voip: '音视频通话', card: '名片', system: '系统消息', other: '其他'
        };
        const AI_LABELS = {
            personal_style: '个人风格', communication_patterns: '交流模式', vocabulary_analysis: '词汇分析',
            overall_evaluation: '综合评价', relationship_summary: '关系总结', interaction_style: '互动风格',
            summary: '总结', analysis: '详细分析', personality: '性格侧写', advice: '相处建议'
        };

        function isDuoData(data) {
            return data.report_type === 'duo' || Boolean(data.participants);
        }

        function rankLimitOf(data) {
            const v = Number(data?.parameters?.ranking_limit || 20);
            return Math.min(100, Math.max(1, Number.isFinite(v) ? v : 20));
        }

        function platformText(value) {
            return String(value || '').split('+').map(p => {
                const k = p.trim();
                return k === 'wechat' ? '微信' : k === 'qq' ? 'QQ' : k;
            }).filter(Boolean).join('+') || '';
        }

        function pad2(n) { return String(n).padStart(2, '0'); }

        function slugName(name) {
            return String(name || '卡片').replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 42);
        }

        function hasAi(ai) {
            if (!ai || typeof ai !== 'object') return false;
            return Object.keys(ai).some(k => ai[k] != null && String(typeof ai[k] === 'object' ? JSON.stringify(ai[k]) : ai[k]).trim().length > 0);
        }

        function aiValueText(val) {
            if (val == null) return '';
            if (typeof val === 'string') return val.trim();
            if (Array.isArray(val)) return val.map(x => (typeof x === 'object' ? Object.entries(x).map(([k, v]) => `${AI_LABELS[k] || k}：${aiValueText(v)}`).join('，') : String(x))).join('\n').trim();
            if (typeof val === 'object') return Object.entries(val).map(([k, v]) => `${AI_LABELS[k] || k}：${aiValueText(v)}`).join('；').trim();
            return String(val);
        }

        function aiEntries(ai) {
            if (!ai || typeof ai !== 'object') return [];
            const out = [];
            Object.entries(ai).forEach(([k, v]) => {
                const t = aiValueText(v);
                if (t) out.push({ title: AI_LABELS[k] || k.replace(/_/g, ' '), text: t });
            });
            return out;
        }

        // 自动换行绘制，支持中文逐字断行与英文单词优先
        function wrapTextLines(ctx, content, maxWidth, size, weight = 400) {
            setFont(ctx, size, weight);
            const lines = [];
            const paragraphs = String(content || '').split(/\n+/);
            paragraphs.forEach(par => {
                const p = par.trim();
                if (!p) return;
                let line = '';
                let i = 0;
                while (i < p.length) {
                    const ch = p[i];
                    const asciiWord = /[A-Za-z0-9]/.test(ch) ? (p.slice(i).match(/^[A-Za-z0-9.'-]+/) || [ch])[0] : ch;
                    const candidate = line + asciiWord;
                    if (line && ctx.measureText(candidate).width > maxWidth) {
                        lines.push(line);
                        line = asciiWord;
                    } else {
                        line = candidate;
                    }
                    i += asciiWord.length;
                }
                if (line) lines.push(line);
            });
            return lines;
        }

        function drawWrappedText(ctx, content, x, y, maxWidth, lineHeight, opts = {}) {
            const lines = wrapTextLines(ctx, content, maxWidth, opts.size || 22, opts.weight || 400);
            const maxLines = opts.maxLines || lines.length;
            const shown = lines.slice(0, maxLines);
            if (lines.length > maxLines && shown.length) {
                shown[shown.length - 1] = fitText(ctx, shown[shown.length - 1] + '…', maxWidth);
            }
            shown.forEach((ln, i) => {
                text(ctx, ln, x, y + i * lineHeight, { size: opts.size || 22, weight: opts.weight || 400, color: opts.color, maxWidth });
            });
            return y + shown.length * lineHeight;
        }

        function drawEmpty(ctx, T, box, title = '暂无数据', sub = '') {
            fillBox(ctx, box.x, box.y, box.w, box.h, 28, T.card, T);
            text(ctx, title, box.x + box.w / 2, box.y + box.h / 2 - (sub ? 18 : 0), { size: 28, weight: 800, color: T.title, align: 'center', baseline: 'middle' });
            if (sub) text(ctx, sub, box.x + box.w / 2, box.y + box.h / 2 + 30, { size: 21, color: T.muted, align: 'center', baseline: 'middle', maxWidth: box.w - 80 });
        }

        function drawBannerStats(ctx, T, x, y, w, items) {
            if (!items || !items.length) return 0;
            const h = 78;
            const gap = 14;
            const cw = (w - gap * (items.length - 1)) / items.length;
            items.slice(0, 4).forEach((it, i) => {
                const bx = x + i * (cw + gap);
                fillBox(ctx, bx, y, cw, h, 18, T.soft, null, false);
                text(ctx, it.label, bx + 18, y + 23, { size: 16, weight: 600, color: T.sub, baseline: 'middle', maxWidth: cw - 36 });
                text(ctx, it.value, bx + 18, y + 55, { size: 27, weight: 800, color: it.color || T.accent, baseline: 'middle', maxWidth: cw - 36 });
            });
            return h + 18;
        }

        function drawStackedBar(ctx, T, x, y, w, h, segments) {
            const total = segments.reduce((s, seg) => s + Math.max(0, Number(seg.value || 0)), 0) || 1;
            ctx.save();
            rr(ctx, x, y, w, h, h / 2);
            ctx.clip();
            let cx = x;
            segments.forEach(seg => {
                const sw = w * (Math.max(0, Number(seg.value || 0)) / total);
                ctx.fillStyle = seg.color;
                ctx.fillRect(cx, y, sw, h);
                cx += sw;
            });
            ctx.restore();
        }

        // 双栏榜单通用绘制（每列自上而下阅读）
        function drawRowListCard(ctx, T, meta, data, formatter, images, H, def) {
            drawBackground(ctx, T, W, H, (def.seed || 120));
            const p = def.params || {};
            drawStandardHeader(ctx, T, W, 0, p.tag || '完整榜单', p.title || def.name, p.subtitle || '');
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            const rows = p.rows || [];
            if (!rows.length) {
                drawEmpty(ctx, T, box, '暂无榜单数据', '当前报告时间范围内没有可统计的记录');
                drawFooter(ctx, T, W, H, meta, 0);
                return;
            }
            fillBox(ctx, box.x, box.y, box.w, box.h, 28, T.card, T);
            let cursorY = box.y + 26;
            const innerX = box.x + 28, innerW = box.w - 56;
            cursorY += drawBannerStats(ctx, T, innerX, cursorY, innerW, p.banner);

            const cols = p.columns || 2;
            const perCol = Math.ceil(rows.length / cols);
            const colGap = 24;
            const colW = (innerW - colGap * (cols - 1)) / cols;
            const bottom = box.y + box.h - 20;
            const rowH = Math.min(p.maxRowH || 76, (bottom - cursorY) / Math.max(1, perCol));
            const blockH = rowH * perCol;
            const startY = cursorY + Math.max(0, (bottom - cursorY - blockH) / 2);

            for (let c = 0; c < cols; c++) {
                const slice = rows.slice(c * perCol, (c + 1) * perCol);
                if (!slice.length) continue;
                const cx = innerX + c * (colW + colGap);
                const maxValW = Math.min(158, Math.max(86, ...slice.map(r => textWidth(ctx, String(r.value || ''), 20, 800) + 14)));
                const badgeMaxChars = Math.max(...slice.map(r => String(r.badge ?? '').length));
                const badgeW = badgeMaxChars <= 2 ? 42 : badgeMaxChars <= 4 ? 60 : 74;
                const hasAvatar = slice.some(r => r.avatar !== undefined && r.showAvatar !== false);
                const avSpace = hasAvatar ? 44 : 0;
                const textX = cx + badgeW + 10 + avSpace;
                const textW = Math.max(60, colW - (textX - cx) - maxValW - 12);

                slice.forEach((r, i) => {
                    const y = startY + i * rowH;
                    const cy = y + rowH / 2;
                    if (i > 0) {
                        ctx.save();
                        ctx.strokeStyle = T.divider;
                        ctx.lineWidth = 1;
                        ctx.beginPath();
                        ctx.moveTo(cx, y);
                        ctx.lineTo(cx + colW, y);
                        ctx.stroke();
                        ctx.restore();
                    }
                    if (r.badge !== undefined && r.badge !== '') {
                        const bw = Math.max(36, Math.min(badgeW, textWidth(ctx, String(r.badge), 16, 800) + 20));
                        fillBox(ctx, cx, cy - 14, bw, 28, 10, hexAlpha(T.accentStrong, r.top ? 0.18 : 0.10), null, false);
                        text(ctx, String(r.badge), cx + bw / 2, cy + 1, { size: String(r.badge).length > 4 ? 14 : 16, weight: 800, color: r.top ? T.accent : T.sub, align: 'center', baseline: 'middle' });
                    }
                    let tx = cx + badgeW + 12;
                    const groupAvatar = r.avatar || (r.userId ? `/api/users/${encodeURIComponent(r.userId)}/avatar` : '');
                    const fp = formatter(r.title, groupAvatar, r.userId);
                    if (hasAvatar && r.showAvatar !== false) {
                        drawAvatarCircle(ctx, fp, tx + 17, cy, Math.min(18, rowH * 0.27), images, T);
                        tx += 44;
                    }
                    const shownTitle = r.isGroup && meta.privacy === 'mask' ? `群聊 ${r.badge || i + 1}` : fp.name;
                    const showSub = Boolean(r.sub) && rowH >= 44;
                    text(ctx, shownTitle, tx, cy - (showSub ? 11 : 0), { size: rowH >= 60 ? 22 : 20, weight: r.top ? 800 : 700, color: r.top ? T.title : T.text, baseline: 'middle', maxWidth: tx > textX ? Math.max(50, textW - (tx - textX)) : textW });
                    if (showSub) {
                        text(ctx, r.sub, tx, cy + 16, { size: 15, color: T.muted, baseline: 'middle', maxWidth: Math.max(50, colW - (tx - cx) - maxValW - 12) });
                    }
                    text(ctx, String(r.value ?? ''), cx + colW, cy, { size: String(r.value ?? '').length > 8 ? 17 : 20, weight: 800, color: r.top ? T.accent : T.title, align: 'right', baseline: 'middle', maxWidth: maxValW });
                });
            }
            drawFooter(ctx, T, W, H, meta, 0);
        }

        // 表格绘制（支持单表或双表并排）
        function drawSimpleTable(ctx, x, y, w, h, headers, rows, T, ratios) {
            if (!rows.length) {
                text(ctx, '暂无数据', x + w / 2, y + h / 2, { size: 22, color: T.muted, align: 'center', baseline: 'middle' });
                return;
            }
            const n = rows.length + 1;
            const rh = Math.min(46, h / n);
            const tableH = rh * n;
            const startY = y + Math.max(0, (h - tableH) / 2);
            const colsW = ratios.map(r => w * r);
            fillBox(ctx, x, startY, w, rh, 12, T.soft, null, false);
            let cx = x;
            headers.forEach((hd, i) => {
                text(ctx, hd, i === 0 ? cx + 12 : cx + colsW[i] - 12, startY + rh / 2, { size: 16, weight: 700, color: T.sub, baseline: 'middle', maxWidth: colsW[i] - 20, align: i === 0 ? 'left' : 'right' });
                cx += colsW[i];
            });
            rows.forEach((row, ri) => {
                const ry = startY + (ri + 1) * rh;
                if (ri % 2 === 1) fillBox(ctx, x, ry + 1, w, rh - 2, 8, T.track, null, false);
                let xx = x;
                row.forEach((cell, ci) => {
                    text(ctx, String(cell), ci === 0 ? xx + 12 : xx + colsW[ci] - 12, ry + rh / 2, { size: 17, weight: ci === 1 ? 700 : 500, color: ci === 1 ? T.title : T.text, baseline: 'middle', maxWidth: colsW[ci] - 20, align: ci === 0 ? 'left' : 'right' });
                    xx += colsW[ci];
                });
            });
        }

        // ---------------- 完整全维度目录构建 ----------------
        function buildCatalog(data, mode = 'nine', baseDefs = []) {
            if (isDuoData(data)) {
                const duoDefs = duoBaseDefs().map(d => ({ id: d.id, kind: 'duo', baseKey: d.id, name: d.name, fileSlug: d.fileSlug, isCore: true }));
                if (mode !== 'full') return duoDefs;
                const extra = [];
                extra.push({ id: 'dHourlyTable', kind: 'ext', extKey: 'dHourlyTable', name: '24小时逐时明细', fileSlug: '双人24小时逐时明细', isCore: false });
                extra.push({ id: 'dMonthTable', kind: 'ext', extKey: 'dMonthTable', name: '月度分布明细表', fileSlug: '双人月度分布明细表', isCore: false });
                if (hasAi(data.ai_analysis)) {
                    extra.push({ id: 'aiAnalysis', kind: 'ext', extKey: 'aiAnalysis', name: 'AI 深度解读', fileSlug: 'AI深度解读', isCore: false });
                }
                return duoDefs.concat(extra);
            }

            const base = baseDefs.map(d => ({
                id: d.id, kind: 'base', baseKey: d.id, name: d.name,
                fileSlug: d.file.replace(/\.png$/i, '').replace(/^\d+_/, ''), isCore: true
            }));
            if (mode !== 'full') return base;
            const frItem = base.find(x => x.id === 'friends');
            if (frItem) { frItem.name = '聊天搭子 Top20（双栏）'; frItem.fileSlug = '聊天搭子Top20'; }

            const limit = rankLimitOf(data);
            const listSize = Math.min(20, limit);
            // 水群专题卡（放在全维度第 10、11 张；精选九图模式仍保持 9 张纯净，可通过「只选水群 2 张」单独导出）
            const ga = data.group_analysis || null;
            const waterCards = [];
            if (ga && (ga.my_top_groups || []).length) {
                const pkH = ga.peak_water_hour || {};
                waterCards.push({
                    id: 'groupWater', kind: 'ext', extKey: 'rows',
                    name: '水群观察：我最爱水的群', fileSlug: '水群观察_我最爱水的群', isCore: false,
                    params: {
                        tag: '水群专题 · 群聊生态', title: '我的水群观察报告',
                        subtitle: '我发的群消息全算 · 群人数标「约」为发言人数估算',
                        columns: 2, maxRowH: 76, seed: 888,
                        banner: [
                            { label: '水群浓度', value: `${ga.water_ratio_pct ?? 0}%`, color: '#0ea5e9' },
                            { label: '我的群发言', value: `${wanText(ga.my_group_messages || 0)} 条`, color: '#6366f1' },
                            { label: '水群天数', value: `${fmt(ga.water_active_days || 0)} 天`, color: '#10b981' },
                            { label: '最爱水群时段', value: `${pkH.hour ?? '-'} 时`, color: '#f59e0b' }
                        ],
                        rows: (ga.my_top_groups || []).slice(0, listSize).map((r, i) => ({
                            title: r.group_name, userId: r.user_id, isGroup: true,
                            avatar: r.avatar || (r.user_id ? `/api/users/${encodeURIComponent(r.user_id)}/avatar` : ''),
                            badge: i + 1, top: i < 3,
                            value: `${fmt(r.my_messages)} 条`,
                            sub: `${r.size_label || ''} · 我占群 ${r.my_share_pct}%`
                        }))
                    }
                });
            }
            if (ga && (ga.lurk_top_groups || []).length) {
                const pkD = ga.peak_water_day || {};
                waterCards.push({
                    id: 'groupLurk', kind: 'ext', extKey: 'rows',
                    name: '水群专题：大群潜水榜', fileSlug: '水群专题_大群潜水榜', isCore: false,
                    params: {
                        tag: '水群专题 · 潜水实录', title: '大群潜水观察',
                        subtitle: '大群(>80人)里我只看不说排行 · 群内消息需 ≥100 条',
                        columns: 2, maxRowH: 76, seed: 916,
                        banner: [
                            { label: '潜水大群数', value: `${fmt(ga.lurk_group_count || 0)} 个`, color: '#0ea5e9' },
                            { label: '一言未发大群', value: `${fmt(ga.silent_large_groups || 0)} 个`, color: '#64748b' },
                            { label: '我在大群发言', value: `${wanText(ga.my_group_in_large || 0)} 条`, color: '#8b5cf6' },
                            { label: '单日最高水群', value: `${fmt(pkD.count || 0)} 条`, color: '#f59e0b' }
                        ],
                        rows: (ga.lurk_top_groups || []).slice(0, listSize).map((r, i) => ({
                            title: r.group_name, userId: r.user_id, isGroup: true,
                            avatar: r.avatar || (r.user_id ? `/api/users/${encodeURIComponent(r.user_id)}/avatar` : ''),
                            badge: i + 1, top: i < 3,
                            value: `${r.my_share_pct}%`,
                            sub: `${r.size_label || ''} · 群${wanText(r.total_messages)} / 我${fmt(r.my_messages)}`
                        }))
                    }
                });
            }

            const social = data.social_analysis || {};
            const deep = data.deep_statistics || {};
            const best = deep.best_friends || {};
            const reply = deep.reply_time || {};
            const conv = deep.conversation || {};
            const vocab = deep.vocabulary || {};
            const bs = data.basic_stats || {};
            const extras = [];
            let seed = 300;
            const pushSpecial = (id, extKey, name, params = {}) => {
                extras.push({ id, kind: 'ext', extKey, name, fileSlug: name, isCore: false, params: { ...(params || {}), seed: (seed += 17) } });
            };

            // 头像与资料补全映射
            const rankMap = new Map();
            (social.rankings || []).forEach(r => {
                if (r.friend_name) rankMap.set(r.friend_name, r);
            });
            const fav = data.friend_avatars || {};
            const resolveAvatar = (name, uid, av) => {
                if (av) return av;
                if (rankMap.get(name)?.avatar) return rankMap.get(name).avatar;
                if (fav[name]?.avatar) return fav[name].avatar;
                return uid ? `/api/users/${encodeURIComponent(uid)}/avatar` : '';
            };
            const resolveUid = (name, uid) => uid || rankMap.get(name)?.user_id || fav[name]?.user_id || null;

            // 分页推送双栏列表
            const pushPages = (key, name, tag, subtitle, rawRows, opts = {}) => {
                const list = Array.isArray(rawRows) ? rawRows : [];
                if (!list.length) return;
                const pageSize = opts.pageSize || 20;
                const pages = Math.ceil(list.length / pageSize);
                for (let p = 0; p < pages; p++) {
                    const chunk = list.slice(p * pageSize, (p + 1) * pageSize);
                    pushSpecial(`${key}_${p + 1}`, 'rows', pages > 1 ? `${name}（${p + 1}/${pages}）` : name, {
                        tag,
                        title: name,
                        subtitle: `${subtitle}${pages > 1 ? ` · 第 ${p + 1}/${pages} 页` : ''}`,
                        columns: 2,
                        rows: chunk.map((r, idx) => ({ ...r, badge: r.badge !== undefined ? r.badge : (opts.startRank ? opts.startRank + p * pageSize + idx : p * pageSize + idx + 1), top: p === 0 && idx < 3 && !opts.noTop })),
                        banner: opts.banner || null
                    });
                }
            };

            // 1. 平台 / 收发 / 时间补充模块
            pushSpecial('directionPlatform', 'directionPlatform', '收发方向与平台明细');
            pushSpecial('hourlyDetail', 'hourlyDetail', '24小时平台与收发分布');
            pushSpecial('weeklyMonthly', 'weeklyMonthly', '周趋势与月度平台');

            // 2. 好友多维榜单（原报告全部榜单，含反向维度 low_send_ratio）
            const totalSocialMsg = Math.max(1, Number(social.private_message_count || bs.private_messages || 0));
            pushPages('sentRank', '我发送最多', '好友多维榜单', '我主动发出的私聊消息数量排行', (social.by_sent || []).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: `${fmt(r.value ?? r.message_count ?? 0)} 条`,
                    sub: r.message_count && (r.value ?? 0) !== r.message_count ? `总互动 ${fmt(r.message_count)} 条` : platformText(r.platforms)
                };
            }), { startRank: 1 });

            pushPages('receivedRank', '我接收最多', '好友多维榜单', '对方发给我的私聊消息数量排行', (social.by_received || []).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: `${fmt(r.value ?? r.message_count ?? 0)} 条`,
                    sub: r.message_count && (r.value ?? 0) !== r.message_count ? `总互动 ${fmt(r.message_count)} 条` : platformText(r.platforms)
                };
            }), { startRank: 1 });

            pushPages('wordRank', '聊天文字最多', '好友多维榜单', '私聊双方合计字数最高（我发+对方，非仅我发）', (social.by_words || []).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: `${wanText(r.value ?? 0)}字`,
                    sub: `${fmt(r.value ?? 0)} 字 · 总消息 ${fmt(r.message_count || 0)} 条`
                };
            }), { startRank: 1 });

            pushPages('highRatio', '我最主动（发送占比）', '好友多维榜单', '双方私聊合计超过 150 条的好友中，我发送占比最高者（同一人 QQ/微信已合并）', (social.high_send_ratio || []).filter(r => Number(r.sent_count || 0) + Number(r.received_count || 0) > 150).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                const pct = Number(r.sent_ratio || 0);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: `${pct}%`,
                    sub: `发 ${fmt(r.sent_count || 0)} · 收 ${fmt(r.received_count || 0)}`,
                    ratio: pct / 100
                };
            }), { startRank: 1 });

            const receiveRatioSource = (social.high_receive_ratio && social.high_receive_ratio.length)
                ? social.high_receive_ratio
                : (social.low_send_ratio || []).map(r => ({
                    ...r,
                    received_ratio: r.received_ratio != null
                        ? r.received_ratio
                        : Math.round((100 - Number(r.sent_ratio || 0)) * 100) / 100
                })).sort((a, b) => Number(b.received_ratio || 0) - Number(a.received_ratio || 0));
            pushPages('highReceiveRatio', '他最主动（接收占比）', '好友多维榜单', '双方私聊合计超过 150 条的好友中，对方发送占比最高者（同一人 QQ/微信已合并）', receiveRatioSource.filter(r => Number(r.sent_count || 0) + Number(r.received_count || 0) > 150).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                const pct = r.received_ratio != null ? Number(r.received_ratio) : Math.round((100 - Number(r.sent_ratio || 0)) * 100) / 100;
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: `${pct}%`,
                    sub: `对方发 ${fmt(r.received_count || 0)} · 我发 ${fmt(r.sent_count || 0)}`,
                    ratio: pct / 100
                };
            }), { startRank: 1 });

            pushPages('groupRank', '群聊热度排行', '群聊维度', '群聊消息量排行与累计字数', (social.group_rankings || []).slice(0, limit).map(r => ({
                title: r.group_name, userId: r.user_id, avatar: resolveAvatar(r.group_name, r.user_id, r.avatar),
                isGroup: true, value: `${fmt(r.message_count)} 条`,
                sub: `累计 ${wanText(r.word_count || 0)} 字`
            })), { startRank: 1 });

            // 互动总榜超过 20 的部分补充页（前 20 已在核心卡 04 双栏完整展示）
            if (limit > 20 && (social.rankings || []).length > 20) {
                pushPages('interactMore', '私聊互动总榜（续）', '好友排行榜', `私聊互动排行第 21 至第 ${Math.min(limit, (social.rankings || []).length)} 名`, (social.rankings || []).slice(20, limit).map(r => ({
                    title: r.friend_name, userId: r.user_id, avatar: resolveAvatar(r.friend_name, r.user_id, r.avatar),
                    value: `${fmt(r.message_count)} 条`, sub: `发 ${fmt(r.sent_count || 0)} · 收 ${fmt(r.received_count || 0)}`
                })), { startRank: 21 });
            }

            // 3. 深度洞察榜单（月度挚友 / 小时挚友 / 每日挚友 / 回复速度 / 对话爆发）
            pushPages('monthFriends', '月度聊天挚友', '深度洞察 · 挚友变化', '每月互动最密集的人', (best.monthly || []).map(x => {
                const uid = resolveUid(x.friend_name, x.user_id);
                const m = Number(String(x.month || '').slice(5, 7)) || 0;
                return {
                    title: x.friend_name, userId: uid, avatar: resolveAvatar(x.friend_name, uid, x.avatar),
                    badge: m ? `${m}月` : String(x.month || ''), value: `${fmt(x.count)} 条`, sub: String(x.month || '')
                };
            }), { noTop: true });

            pushPages('hourFriends', '24小时常聊对象', '深度洞察 · 时段挚友', '每个小时最容易聊到的人（共 24 个小时）', (best.hourly || []).map(x => {
                const uid = resolveUid(x.friend_name, x.user_id);
                return {
                    title: x.friend_name, userId: uid, avatar: resolveAvatar(x.friend_name, uid, x.avatar),
                    badge: `${Number(x.hour)}时`, value: `${fmt(x.count)} 条`, sub: '该时段最常聊'
                };
            }), { pageSize: 24, noTop: true });

            pushPages('dailyFriends', '每日最常聊的人', '深度洞察 · 每日挚友', '近期每个活跃日期互动最多的人', (best.daily || []).map(x => {
                const uid = resolveUid(x.friend_name, x.user_id);
                const ds = String(x.date || '').slice(5);
                const parts = ds.split('-');
                const badge = parts.length === 2 ? `${Number(parts[0])}/${Number(parts[1])}` : String(x.date || '');
                return {
                    title: x.friend_name, userId: uid, avatar: resolveAvatar(x.friend_name, uid, x.avatar),
                    badge, value: `${fmt(x.count)} 条`, sub: String(x.date || '')
                };
            }), { pageSize: 20, noTop: true });

            const myOverall = reply.my_reply?.overall || {};
            pushPages('myReplyRank', '我回复谁最快', '深度洞察 · 回复速度', '我回复各好友的平均速度排行（越短越快）', (reply.my_reply?.ranking || []).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: r.avg_text || `${Math.round(r.avg_seconds || 0)}秒`,
                    sub: `中位 ${r.median_text || '-'} · 样本 ${fmt(r.count || 0)}`
                };
            }), {
                startRank: 1,
                banner: [
                    { label: '我的整体中位回复', value: myOverall.median_text || '-' },
                    { label: '我的整体平均回复', value: myOverall.avg_text || '-' },
                    { label: '有效回复样本', value: `${fmt(myOverall.count || 0)} 次` }
                ]
            });

            const frOverall = reply.friend_reply?.overall || {};
            pushPages('friendReplyRank', '谁回我最快', '深度洞察 · 回复速度', '对方回复我的平均速度排行', (reply.friend_reply?.ranking || []).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: r.avg_text || `${Math.round(r.avg_seconds || 0)}秒`,
                    sub: `中位 ${r.median_text || '-'} · 样本 ${fmt(r.count || 0)}`
                };
            }), {
                startRank: 1,
                banner: [
                    { label: '对方整体中位回复', value: frOverall.median_text || '-', },
                    { label: '对方整体平均回复', value: frOverall.avg_text || '-' },
                    { label: '有效回复样本', value: `${fmt(frOverall.count || 0)} 次` }
                ]
            });

            pushPages('burstRank', '连续对话爆发排行', '深度洞察 · 对话节奏', '短时间内连续互动最密集的一次对话规模', (conv.burst_rankings || []).slice(0, limit).map(r => {
                const uid = resolveUid(r.friend_name, r.user_id);
                return {
                    title: r.friend_name, userId: uid, avatar: resolveAvatar(r.friend_name, uid, r.avatar),
                    value: `${fmt(r.max_continuous_messages)} 连`,
                    sub: `累计互动 ${fmt(r.message_count || 0)} 条`
                };
            }), { startRank: 1 });

            // 4. 专属词云（我的词云、对方高频词）与句长极值、月度明细表、AI 分析
            const byFreq = arr => (arr || []).slice().sort((a, b) => Number(b.frequency ?? b.count ?? b.weight ?? 0) - Number(a.frequency ?? a.count ?? a.weight ?? 0));
            if ((vocab.sent_keywords || []).length) pushSpecial('cloudSent', 'cloudExtra', '我的专属词云', { tag: '词频分析', title: '我的词云与高频口头禅', subtitle: '只统计我发出的文字 · 上方词云 + 下方出现次数 Top 10', words: byFreq(vocab.sent_keywords) });
            if ((vocab.received_keywords || []).length) pushSpecial('cloudReceived', 'cloudExtra', '对方的高频词', { tag: '词频分析', title: '对方常说的话', subtitle: '统计对方发来的消息高频词 · 上方词云 + 下方出现次数 Top 10', words: byFreq(vocab.received_keywords) });

            if (deep.message_length && (deep.message_length.overall || deep.message_length.sent)) {
                pushSpecial('lengthDetail', 'lengthDetail', '句长统计与极值明细');
            }
            if (bs.platform_detail || (data.time_analysis?.monthly_distribution || []).length) {
                pushSpecial('monthTable', 'monthTable', '月度分布完整明细');
            }
            if (hasAi(data.ai_analysis)) {
                pushSpecial('aiAnalysis', 'aiAnalysis', 'AI 深度解读');
            }
            return base.concat(waterCards, extras);
        }


        function duoBaseDefs() {
            return [
                { id: 'dCover', name: '双人名片封面', fileSlug: '封面_我们的聊天名片' },
                { id: 'dParticipants', name: '双方发言画像', fileSlug: '对话双方发言对比' },
                { id: 'dRhythm24', name: '24小时互动曲线', fileSlug: '双人24小时活跃曲线' },
                { id: 'dMonthly', name: '月度互动走势', fileSlug: '双人月度消息走势' },
                { id: 'dWeekday', name: '星期默契分布', fileSlug: '双人星期默契分布' },
                { id: 'dInteraction', name: '回复与对话节奏', fileSlug: '双人回复与对话节奏' },
                { id: 'dStyle', name: '消息类型成分', fileSlug: '双人消息类型与平台' },
                { id: 'dWords', name: '共同词云', fileSlug: '双人共同聊天词云' },
                { id: 'dMoments', name: '我们的高光时刻', fileSlug: '我们的高光时刻' }
            ];
        }

        // ---------------- 扩展卡片绘制 ----------------
        function renderExtra(ctx, T, meta, data, formatter, images, H, def) {
            switch (def.extKey) {
                case 'rows': return drawRowListCard(ctx, T, meta, data, formatter, images, H, def);
                case 'directionPlatform': return drawDirectionPlatform(ctx, T, meta, data, H, def);
                case 'hourlyDetail': return drawHourlyDetail(ctx, T, meta, data, H, def);
                case 'weeklyMonthly': return drawWeeklyMonthly(ctx, T, meta, data, H, def);
                case 'lengthDetail': return drawLengthDetail(ctx, T, meta, data, formatter, H, def);
                case 'monthTable': return drawMonthTable(ctx, T, meta, data, H, def);
                case 'cloudExtra': return drawCloudExtra(ctx, T, meta, data, H, def);
                case 'aiAnalysis': return drawAiAnalysis(ctx, T, meta, data, H, def);
                case 'dHourlyTable': return drawDuoHourlyTable(ctx, T, meta, data, H, def);
                case 'dMonthTable': return drawDuoMonthTable(ctx, T, meta, data, H, def);
                default: {
                    drawBackground(ctx, T, W, H, 1);
                    drawStandardHeader(ctx, T, W, 0, '导出卡片', def.name, '');
                    drawEmpty(ctx, T, { x: 64, y: 236, w: W - 128, h: H - 360 }, '未知卡片类型');
                    drawFooter(ctx, T, W, H, meta, 0);
                }
            }
        }

        function drawDirectionPlatform(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 311);
            const bs = data.basic_stats || {};
            drawStandardHeader(ctx, T, W, 0, '核心概览补充', '收发方向与平台明细', '我发出的消息、收到的消息，以及不同平台的分工');

            const topY = 236, botY = H - 124;
            const priv = Number(bs.private_messages || 0), grp = Number(bs.group_messages || 0);
            const pSum = Math.max(1, priv + grp);
            const sent = Number(bs.sent_messages || 0), recv = Number(bs.received_messages || 0);
            const chips = [
                { label: '我发送的消息', val: wanText(sent), sub: `${wanText(bs.sent_words || 0)}字 · 含我在群里的发言`, color: T.accent },
                { label: '我接收的消息', val: wanText(recv), sub: `${wanText(bs.received_words || 0)}字 · 私聊与小群收到`, color: T.accent2 },
                { label: '私聊占比', val: `${(priv / pSum * 100).toFixed(1)}%`, sub: `${wanText(priv)} 条一对一`, color: T.palette[2] },
                { label: '群聊占比', val: `${(grp / pSum * 100).toFixed(1)}%`, sub: `${wanText(grp)} 条群消息`, color: T.palette[3] }
            ];
            const gap = 18, cw4 = (W - 128 - gap * 3) / 4;
            chips.forEach((c, i) => {
                const x = 64 + i * (cw4 + gap), y = topY, ch = 166;
                fillBox(ctx, x, y, cw4, ch, 24, T.card, T);
                text(ctx, c.label, x + 22, y + 36, { size: 19, weight: 700, color: T.sub, baseline: 'middle' });
                text(ctx, c.val, x + 20, y + 92, { size: 44, weight: 800, color: c.color, baseline: 'middle', numeric: true, maxWidth: cw4 - 40 });
                text(ctx, c.sub, x + 22, y + 136, { size: 15, color: T.muted, baseline: 'middle', maxWidth: cw4 - 40 });
            });

            // 平台明细两张卡
            const pd = bs.platform_detail || {};
            const pdKeys = (Object.keys(pd).length ? Object.keys(pd) : ['wechat', 'qq']).sort((a, b) => ({ wechat: 0, qq: 1 }[a] ?? 9) - ({ wechat: 0, qq: 1 }[b] ?? 9));
            const pName = k => k === 'wechat' ? '微信' : k === 'qq' ? 'QQ' : k;
            const pColor = k => k === 'wechat' ? '#16a34a' : k === 'qq' ? '#0284c7' : T.accent;
            const py = topY + 186;
            const ph = Math.min(330, Math.max(280, (botY - py - 22) * 0.62));
            const pw = (W - 128 - 24) / 2;
            pdKeys.slice(0, 2).forEach((k, i) => {
                const d = pd[k] || { total: bs.platform_distribution?.[k] || 0, sent: 0, received: 0, words: 0 };
                const x = 64 + i * (pw + 24);
                fillBox(ctx, x, py, pw, ph, 28, T.card, T);
                const pTxtColor = T.dark ? (k === 'wechat' ? '#4ade80' : k === 'qq' ? '#38bdf8' : T.accent) : pColor(k);
                pill(ctx, pName(k), x + 30, py + 28, { bg: hexAlpha(pColor(k), T.dark ? 0.22 : 0.14), color: pTxtColor, size: 20, h: 40 });
                text(ctx, wanText(d.total), x + 30, py + 134, { size: 62, weight: 800, color: T.title, baseline: 'middle', numeric: true });
                text(ctx, `条消息（占 ${(Number(d.total || 0) / Math.max(1, Number(bs.total_messages || d.total)) * 100).toFixed(1)}%）`, x + 32, py + 184, { size: 20, color: T.muted, baseline: 'middle' });
                const barY = py + 214;
                drawStackedBar(ctx, T, x + 30, barY, pw - 60, 22, [
                    { value: d.sent, color: T.accent }, { value: d.received, color: T.accent2 }
                ]);
                const midY = barY + 52;
                text(ctx, `发 ${fmt(d.sent)} · 收 ${fmt(d.received)}`, x + 30, midY, { size: 20, weight: 700, color: T.sub, baseline: 'middle' });
                text(ctx, d.sent_words != null ? `我发 ${wanText(d.sent_words)} 字` : `${wanText(d.words || 0)} 字`, x + pw - 30, midY, { size: 20, weight: 700, color: T.title, align: 'right', baseline: 'middle' });
            });

            // 底部首末消息与文本占比
            const by = py + ph + 22;
            const bh = Math.max(140, botY - by);
            if (bh > 90) {
                fillBox(ctx, 64, by, W - 128, bh, 26, T.card, T);
                const firstAt = String(bs.first_message_at || '').slice(0, 16);
                const lastAt = String(bs.last_message_at || '').slice(0, 16);
                const textRatio = ((Number(bs.text_messages || 0) / Math.max(1, Number(bs.total_messages || 1))) * 100).toFixed(1);
                const colW = (W - 128) / 2;
                text(ctx, '第一条消息', 64 + 32, by + 40, { size: 19, weight: 600, color: T.muted, baseline: 'middle' });
                text(ctx, firstAt || '-', 64 + 32, by + 88, { size: 28, weight: 800, color: T.title, baseline: 'middle', numeric: true });
                text(ctx, '最近一条消息', 64 + colW + 24, by + 40, { size: 19, weight: 600, color: T.muted, baseline: 'middle' });
                text(ctx, lastAt || '-', 64 + colW + 24, by + 88, { size: 28, weight: 800, color: T.title, baseline: 'middle', numeric: true });
                if (bh >= 210) {
                    const textPct = ((Number(bs.text_messages || 0) / Math.max(1, Number(bs.total_messages || 1))) * 100).toFixed(1);
                    text(ctx, `其中文本与引用类消息 ${wanText(bs.text_messages || 0)} 条（${textPct}%） · 平均每条 ${Number(bs.avg_words_per_message || 0).toFixed(1)} 字`, 64 + 32, by + bh - 38, { size: 20, weight: 600, color: T.sub, baseline: 'middle' });
                }
            }
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawHourlyDetail(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 331);
            const ta = data.time_analysis || {};
            drawStandardHeader(ctx, T, W, 0, '时间细分', '24小时的平台与收发分工', '什么时候更爱用微信，什么时候更爱用 QQ；哪个时段我在说、哪个时段在听');

            const boxTop = 236, boxBot = H - 124;
            const halfH = (boxBot - boxTop - 22 - 130) / 2;
            // 上卡：微信 vs QQ 堆叠柱状
            const b1 = { x: 64, y: boxTop, w: W - 128, h: halfH };
            fillBox(ctx, b1.x, b1.y, b1.w, b1.h, 28, T.card, T);
            text(ctx, '逐小时平台分布', b1.x + 30, b1.y + 40, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            pill(ctx, '微信', b1.x + b1.w - 210, b1.y + 22, { dot: '#16a34a', bg: T.soft, color: T.sub, size: 16, h: 34 });
            pill(ctx, 'QQ', b1.x + b1.w - 116, b1.y + 22, { dot: '#0284c7', bg: T.soft, color: T.sub, size: 16, h: 34 });

            const hp = ta.hourly_platform_distribution || [];
            const wxVals = [], qqVals = [];
            for (let h = 0; h < 24; h++) {
                const row = hp.find(x => Number(x.hour) === h) || {};
                wxVals.push(Number(row.wechat || 0));
                qqVals.push(Number(row.qq || 0));
            }
            drawStackedHourBars(ctx, T, b1.x + 36, b1.y + 74, b1.w - 72, b1.h - 100, [
                { values: wxVals, color: '#16a34a' }, { values: qqVals, color: '#0284c7' }
            ], true);

            // 下卡：收发方向分组柱状
            const b2 = { x: 64, y: b1.y + b1.h + 22, w: W - 128, h: halfH };
            fillBox(ctx, b2.x, b2.y, b2.w, b2.h, 28, T.card, T);
            text(ctx, '逐小时收发方向', b2.x + 30, b2.y + 40, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            pill(ctx, '我发送', b2.x + b2.w - 228, b2.y + 22, { dot: T.accentStrong, bg: T.soft, color: T.sub, size: 16, h: 34 });
            pill(ctx, '我接收', b2.x + b2.w - 116, b2.y + 22, { dot: T.accent2, bg: T.soft, color: T.sub, size: 16, h: 34 });
            const hd = ta.hourly_direction_distribution || [];
            const sVals = [], rVals = [];
            for (let h = 0; h < 24; h++) {
                const row = hd.find(x => Number(x.hour) === h) || {};
                sVals.push(Number(row.sent || 0));
                rVals.push(Number(row.received || 0));
            }
            drawStackedHourBars(ctx, T, b2.x + 36, b2.y + 74, b2.w - 72, b2.h - 100, [
                { values: sVals, color: T.accentStrong }, { values: rVals, color: T.accent2 }
            ], false);

            // 底部三摘要
            const sy = b2.y + b2.h + 22, sh = Math.max(88, boxBot - sy);
            const peaks = [
                { label: '微信最忙时段', vals: wxVals, color: '#16a34a' },
                { label: 'QQ 最忙时段', vals: qqVals, color: '#0284c7' },
                { label: '我最爱发言时段', vals: sVals, color: T.accent }
            ];
            const pw3 = (W - 128 - 36) / 3;
            peaks.forEach((p, i) => {
                let bestH = 0;
                p.vals.forEach((v, h) => { if (v > p.vals[bestH]) bestH = h; });
                const x = 64 + i * (pw3 + 18);
                fillBox(ctx, x, sy, pw3, sh, 22, T.card, T);
                text(ctx, p.label, x + 24, sy + sh * 0.32, { size: 18, weight: 600, color: T.muted, baseline: 'middle' });
                text(ctx, `${pad2(bestH)}:00  ·  ${wanText(p.vals[bestH])} 条`, x + 24, sy + sh * 0.72, { size: 26, weight: 800, color: p.color, baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawStackedHourBars(ctx, T, x, y, w, h, series, stacked) {
            const n = 24;
            const maxV = stacked
                ? Math.max(...Array.from({ length: n }, (_, i) => series.reduce((s, sr) => s + Number(sr.values[i] || 0), 0)), 1)
                : Math.max(...series.flatMap(sr => sr.values.map(Number)), 1);
            const slot = w / n;
            for (let g = 0; g <= 2; g++) {
                const gy = y + h * (1 - g / 2);
                ctx.save();
                ctx.strokeStyle = T.gridLine;
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(x, gy);
                ctx.lineTo(x + w, gy);
                ctx.stroke();
                ctx.restore();
            }
            for (let i = 0; i < n; i++) {
                if (stacked) {
                    let cy = y + h;
                    series.forEach(sr => {
                        const v = Number(sr.values[i] || 0);
                        const bh = (v / maxV) * h;
                        if (bh > 0) fillBox(ctx, x + i * slot + slot * 0.18, cy - bh, slot * 0.64, bh, 2, sr.color, null, false);
                        cy -= bh;
                    });
                } else {
                    const bw = slot * 0.36;
                    series.forEach((sr, si) => {
                        const bh = (Number(sr.values[i] || 0) / maxV) * h;
                        if (bh > 0) fillBox(ctx, x + i * slot + slot * 0.12 + si * bw, y + h - bh, bw, bh, 2, sr.color, null, false);
                    });
                }
                if (i % 3 === 0) text(ctx, `${pad2(i)}`, x + i * slot + slot / 2, y + h + 20, { size: 15, color: T.muted, align: 'center', baseline: 'middle', numeric: true });
            }
        }

        function drawWeeklyMonthly(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 353);
            const ta = data.time_analysis || {};
            drawStandardHeader(ctx, T, W, 0, '时间趋势', '周趋势与月度平台构成', '在月度与日历之外，看清每一周的起落与平台偏好的变化');

            const weekly = ta.weekly_distribution || [];
            const monthly = ta.monthly_distribution || [];
            const topY = 236, botY = H - 124;
            const wkH = (botY - topY - 22) * 0.52;
            const b1 = { x: 64, y: topY, w: W - 128, h: wkH };
            fillBox(ctx, b1.x, b1.y, b1.w, b1.h, 28, T.card, T);
            const wVals = weekly.map(w => Number(w.count || 0));
            let maxWIdx = 0;
            wVals.forEach((v, i) => { if (v > wVals[maxWIdx]) maxWIdx = i; });
            text(ctx, '每周消息走势', b1.x + 30, b1.y + 40, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            if (weekly[maxWIdx]) text(ctx, `峰值 ${weekly[maxWIdx].week} · ${fmt(weekly[maxWIdx].count)} 条`, b1.x + b1.w - 30, b1.y + 40, { size: 19, weight: 700, color: T.accent, align: 'right', baseline: 'middle' });
            if (wVals.length > 1) {
                const { box: lb } = drawLineArea(ctx, wVals, { x: b1.x + 18, y: b1.y + 58, w: b1.w - 36, h: b1.h - 78 }, T.accentStrong, T, { padL: 62, padR: 22, padT: 34, padB: 40 });
                const step = Math.max(1, Math.ceil(weekly.length / 9));
                for (let i = 0; i < weekly.length; i += step) {
                    const xx = lb.x + lb.w * (weekly.length <= 1 ? 0.5 : i / (weekly.length - 1));
                    text(ctx, String(weekly[i].week || '').slice(5) || `W${i + 1}`, xx, b1.y + b1.h - 22, { size: 15, color: T.muted, align: 'center', baseline: 'middle' });
                }

            } else {
                text(ctx, '暂无周趋势数据', b1.x + b1.w / 2, b1.y + b1.h / 2, { size: 22, color: T.muted, align: 'center' });
            }

            const b2 = { x: 64, y: b1.y + b1.h + 22, w: W - 128, h: botY - (b1.y + b1.h + 22) };
            fillBox(ctx, b2.x, b2.y, b2.w, b2.h, 28, T.card, T);
            text(ctx, '每月微信 / QQ 平台构成', b2.x + 30, b2.y + 40, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            if (monthly.length) {
                const wxM = monthly.map(m => Number(m.wechat || 0)), qqM = monthly.map(m => Number(m.qq || 0));
                const hasSplit = wxM.some(v => v > 0) || qqM.some(v => v > 0);
                if (hasSplit) {
                    drawStackedMonthBars(ctx, T, b2.x + 30, b2.y + 78, b2.w - 60, b2.h - 116, monthly, wxM, qqM);
                    pill(ctx, '微信', b2.x + b2.w - 212, b2.y + 22, { dot: '#16a34a', bg: T.soft, color: T.sub, size: 15, h: 34 });
                    pill(ctx, 'QQ', b2.x + b2.w - 118, b2.y + 22, { dot: '#0284c7', bg: T.soft, color: T.sub, size: 15, h: 34 });
                } else {
                    drawBarsVertical(ctx, monthly.map(m => `${Number(String(m.month || '').slice(5))}月`), monthly.map(m => Number(m.count || 0)), { x: b2.x + 18, y: b2.y + 64, w: b2.w - 36, h: b2.h - 80 }, T, { showValues: true, valueSize: 14, labelSize: 16 });
                }
            } else {
                text(ctx, '暂无月度数据', b2.x + b2.w / 2, b2.y + b2.h / 2, { size: 22, color: T.muted, align: 'center' });
            }
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawStackedMonthBars(ctx, T, x, y, w, h, monthly, wxM, qqM) {
            const n = monthly.length || 1;
            const maxV = Math.max(...monthly.map((m, i) => wxM[i] + qqM[i]), 1);
            const slot = w / n;
            const barW = Math.min(46, slot * 0.62);
            monthly.forEach((m, i) => {
                const cx = x + i * slot + (slot - barW) / 2;
                const h1 = (wxM[i] / maxV) * (h - 30), h2 = (qqM[i] / maxV) * (h - 30);
                if (h1 > 0) fillBox(ctx, cx, y + h - h1, barW, h1, 3, '#16a34a', null, false);
                if (h2 > 0) fillBox(ctx, cx, y + h - h1 - h2, barW, h2, 3, '#0284c7', null, false);
                text(ctx, `${Number(String(m.month || '').slice(5, 7)) || (i + 1)}月`, cx + barW / 2, y + h + 18, { size: n > 14 ? 13 : 16, color: T.sub, align: 'center', baseline: 'middle' });
            });
        }

        function drawLengthDetail(ctx, T, meta, data, formatter, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 367);
            const ml = data.deep_statistics?.message_length || {};
            drawStandardHeader(ctx, T, W, 0, '句长统计', '一句话的长度里藏着性格', '句长仅统计文本与引用回复字符（含标点）· 不公开消息原文');
            const topY = 236, botY = H - 124;

            // 上方句长统计表
            const tb = { x: 64, y: topY, w: W - 128, h: 286 };
            fillBox(ctx, tb.x, tb.y, tb.w, tb.h, 28, T.card, T);
            drawSimpleTable(ctx, tb.x + 26, tb.y + 24, tb.w - 52, tb.h - 48,
                ['对象', '平均字数', '中位数', '最短', '最长', '统计条数'],
                [
                    ['整体（文本/回复）', ml.overall?.avg ?? '-', ml.overall?.median ?? '-', ml.overall?.min ?? '-', ml.overall?.max ?? '-', fmt(ml.overall?.count || 0)],
                    ['我发出的文本', ml.sent?.avg ?? '-', ml.sent?.median ?? '-', ml.sent?.min ?? '-', ml.sent?.max ?? '-', fmt(ml.sent?.count || 0)],
                    ['他人（含小群）', ml.received?.avg ?? '-', ml.received?.median ?? '-', ml.received?.min ?? '-', ml.received?.max ?? '-', fmt(ml.received?.count || 0)]
                ], T, [0.24, 0.15, 0.14, 0.13, 0.15, 0.19]);

            // 下方最长消息榜单（只展示字数、时间、对象）
            const longest = (ml.longest_messages || []).slice(0, 10);
            const lb = { x: 64, y: tb.y + tb.h + 22, w: W - 128, h: botY - (tb.y + tb.h + 22) };
            fillBox(ctx, lb.x, lb.y, lb.w, lb.h, 28, T.card, T);
            text(ctx, '最长的十条消息', lb.x + 28, lb.y + 40, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            text(ctx, '默认保护隐私不展示原文', lb.x + lb.w - 28, lb.y + 40, { size: 18, color: T.muted, align: 'right', baseline: 'middle' });

            const perCol = 5;
            const colW = (lb.w - 84) / 2;
            const availListH = lb.y + lb.h - 22 - (lb.y + 74);
            const rowH = Math.min(88, Math.max(40, availListH / perCol));
            const startY = lb.y + 74 + Math.max(0, (availListH - rowH * perCol) / 2);
            longest.forEach((r, i) => {
                const col = Math.floor(i / perCol), row = i % perCol;
                const x = lb.x + 28 + col * (colW + 28), y = startY + row * rowH;
                text(ctx, pad2(i + 1), x, y + rowH / 2, { size: 20, weight: 800, color: i < 3 ? T.accent : T.muted, baseline: 'middle', numeric: true });
                const fpName = formatter(r.friend_name || '未知', r.avatar || '', r.user_id || null).name;
                text(ctx, fpName, x + 44, y + rowH / 2 - 11, { size: 21, weight: 700, color: T.title, baseline: 'middle', maxWidth: colW - 230 });
                text(ctx, String(r.timestamp || '').slice(5, 16), x + 44, y + rowH / 2 + 16, { size: 14, color: T.muted, baseline: 'middle' });
                text(ctx, `${fmt(r.word_count || 0)} 字`, x + colW, y + rowH / 2, { size: 23, weight: 800, color: i === 0 ? T.accent : T.title, align: 'right', baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawMonthTable(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 389);
            const ta = data.time_analysis || {};
            const monthly = ta.monthly_distribution || [];
            drawStandardHeader(ctx, T, W, 0, '完整明细数据', '月度分布完整明细', '主口径计入消息按月汇总 · 占比分母为全部月份合计');
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            if (!monthly.length) {
                drawEmpty(ctx, T, box);
                drawFooter(ctx, T, W, H, meta, 0);
                return;
            }
            fillBox(ctx, box.x, box.y, box.w, box.h, 28, T.card, T);
            const total = monthly.reduce((s, m) => s + Number(m.count || 0), 0) || 1;
            const rows = monthly.slice(0, 24).map(m => {
                const label = `${Number(String(m.month || '').slice(5, 7)) || m.month}月`;
                return [m.month || label, fmt(m.count), fmt(m.wechat || 0), fmt(m.qq || 0), `${(Number(m.count || 0) / total * 100).toFixed(1)}%`];
            });
            drawSimpleTable(ctx, box.x + 28, box.y + 24, box.w - 56, box.h - 48, ['月份', '消息总数', '微信', 'QQ', '占比'], rows, T, [0.20, 0.23, 0.19, 0.19, 0.19]);
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawCloudExtra(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 401);
            const p = def.params || {};
            drawStandardHeader(ctx, T, W, 0, p.tag || '词频分析', p.title || '高频词云', p.subtitle || '');
            const boxTop = 236, boxBot = H - 124;
            const cloudH = (boxBot - boxTop - 22) * 0.68;
            const cb = { x: 64, y: boxTop, w: W - 128, h: cloudH };
            fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 28, T.card, T);
            layoutWordCloud(ctx, p.words || [], { x: cb.x + 26, y: cb.y + 26, w: cb.w - 52, h: cb.h - 52 }, T);

            const pb = { x: 64, y: cb.y + cb.h + 22, w: W - 128, h: boxBot - (cb.y + cb.h + 22) };
            fillBox(ctx, pb.x, pb.y, pb.w, pb.h, 28, T.card, T);
            text(ctx, 'Top 10 高频词出现次数', pb.x + 28, pb.y + 36, { size: 22, weight: 800, color: T.title, baseline: 'middle' });
            const top10 = (p.words || []).slice(0, 10);
            const colW = (pb.w - 84) / 2;
            const availH = pb.h - 84;
            const rowH = Math.min(56, Math.max(28, availH / 5));
            const startY = pb.y + 68 + Math.max(0, (availH - rowH * 5) / 2);
            top10.forEach((k, i) => {
                const col = Math.floor(i / 5), row = i % 5;
                const x = pb.x + 28 + col * (colW + 28);
                const cy = startY + row * rowH + rowH / 2;
                text(ctx, pad2(i + 1), x + 10, cy, { size: 17, weight: 800, color: i < 3 ? T.accent : T.muted, align: 'center', baseline: 'middle', numeric: true });
                text(ctx, String(k.word || ''), x + 34, cy, { size: 20, weight: 700, color: T.title, baseline: 'middle', maxWidth: colW - 140 });
                text(ctx, `${fmt(k.frequency ?? k.count ?? k.weight)} 次`, x + colW, cy, { size: 18, weight: 700, color: T.accent, align: 'right', baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawAiAnalysis(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, def.params?.seed || 419);
            drawStandardHeader(ctx, T, W, 0, 'AI 智能解读', 'AI 眼中的聊天画像', '由大模型根据聊天文本生成的风格、模式与综合评价');
            const entries = aiEntries(data.ai_analysis).slice(0, 4);
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            if (!entries.length) {
                drawEmpty(ctx, T, box, '暂无 AI 分析结果');
                drawFooter(ctx, T, W, H, meta, 0);
                return;
            }
            const gap = 22;
            const cols = entries.length === 1 ? 1 : 2;
            const rows = Math.ceil(entries.length / cols);
            const cw = (box.w - gap * (cols - 1)) / cols;
            const ch = (box.h - gap * (rows - 1)) / rows;
            entries.forEach((en, i) => {
                const x = box.x + (i % cols) * (cw + gap), y = box.y + Math.floor(i / cols) * (ch + gap);
                fillBox(ctx, x, y, cw, ch, 26, T.card, T);
                pill(ctx, pad2(i + 1), x + 26, y + 24, { w: 40, h: 34, padX: 0, size: 17, bg: T.soft, color: T.accent });
                text(ctx, en.title, x + 80, y + 42, { size: 26, weight: 800, color: T.title, baseline: 'middle', maxWidth: cw - 110 });
                // 根据卡片高度估算可容纳行数，避免长文本溢出
                const lineH = 33, fontSize = 21;
                const maxLines = Math.max(3, Math.floor((ch - 100) / lineH));
                drawWrappedText(ctx, en.text, x + 28, y + 102, cw - 56, lineH, { size: fontSize, color: T.sub, maxLines });
            });
            drawFooter(ctx, T, W, H, meta, 0);
        }

        // ---------------- 双人报告专属卡片 ----------------
        function duoNames(data, formatter) {
            const u1 = data.participants?.user1 || {};
            const u2 = data.participants?.user2 || {};
            const n1 = u1.name || u1.real_name || u1.nickname || '我';
            const n2 = u2.name || u2.real_name || u2.nickname || '对方';
            const av1 = u1.avatar_url || '';
            const av2 = u2.avatar_url || (u2.id ? `/api/users/${encodeURIComponent(u2.id)}/avatar` : '');
            return {
                u1, u2,
                name1: n1,
                name2: formatter(n2, av2, u2.id).name,
                p1: { name: n1, avatarChar: n1.slice(0, 1), avatar: av1, color: '#7c3aed' },
                p2: formatter(n2, av2, u2.id)
            };
        }

        function duoHourlyArray(data) {
            const raw = data.time_distribution?.hourly_distribution || [];
            return Array.from({ length: 24 }, (_, h) => {
                if (typeof raw[h] === 'number') return Number(raw[h] || 0);
                const found = raw.find(x => Number(x.hour) === h);
                return found ? Number(found.count || 0) : 0;
            });
        }

        function duoMonthlyArray(data) {
            const obj = data.time_distribution?.monthly_distribution || {};
            const keys = Object.keys(obj).sort();
            if (!keys.length) return [];
            // 补齐首尾月份之间缺失的月份（无消息月份显示 0），避免柱子跳月误导
            const out = [];
            let [y, m] = keys[0].split('-').map(Number);
            const [ey, em] = keys[keys.length - 1].split('-').map(Number);
            let guard = 0;
            while ((y < ey || (y === ey && m <= em)) && guard < 240) {
                const key = `${y}-${pad2(m)}`;
                out.push({ month: key, count: Number(obj[key] || 0) });
                m += 1;
                if (m > 12) { m = 1; y += 1; }
                guard++;
            }
            return out;
        }

        function duoWeekdayArray(data) {
            const raw = data.time_distribution?.weekday_distribution || [];
            return WD_LABELS.map((_, i) => {
                if (typeof raw[i] === 'number') return Number(raw[i] || 0);
                const found = raw.find(x => x.weekday === WD_LABELS[i]);
                return found ? Number(found.count || 0) : 0;
            });
        }

        function renderDuo(ctx, T, meta, data, formatter, images, H, def) {
            switch (def.baseKey) {
                case 'dCover': return duoCover(ctx, T, meta, data, formatter, images, H);
                case 'dParticipants': return duoParticipants(ctx, T, meta, data, formatter, images, H);
                case 'dRhythm24': return duoRhythm24(ctx, T, meta, data, images, H);
                case 'dMonthly': return duoMonthly(ctx, T, meta, data, H);
                case 'dWeekday': return duoWeekday(ctx, T, meta, data, H);
                case 'dInteraction': return duoInteraction(ctx, T, meta, data, formatter, H);
                case 'dStyle': return duoStyle(ctx, T, meta, data, H);
                case 'dWords': return duoWords(ctx, T, meta, data, H);
                case 'dMoments': return duoMoments(ctx, T, meta, data, formatter, H);
                default: return duoCover(ctx, T, meta, data, formatter, images, H);
            }
        }

        function duoCover(ctx, T, meta, data, formatter, images, H) {
            drawBackground(ctx, T, W, H, 611);
            const bs = data.basic_stats || {};
            const u1s = bs.user1_stats || {}, u2s = bs.user2_stats || {};
            const names = duoNames(data, formatter);
            const inter = data.interaction_analysis || {};
            const totalChars = Number(u1s.character_count || 0) + Number(u2s.character_count || 0);
            const totalMsg = Number(bs.total_messages || 0);
            const m1 = Number(u1s.message_count || 0), m2 = Number(u2s.message_count || 0);
            const extraH = Math.max(0, H - 1080);

            pill(ctx, meta.title, 64, 56, { bg: T.soft, color: T.accent, dot: T.accentStrong, size: 22, h: 46 });
            text(ctx, pageIndicatorText(meta), W - 64, 80, { size: 24, weight: 700, color: T.muted, align: 'right', baseline: 'middle', numeric: true });

            text(ctx, `${meta.yearLabel}`, 60, 232, { size: meta.yearLabel.length <= 4 ? 108 : 84, weight: 800, color: T.accent, numeric: true });
            text(ctx, '属于我们的聊天纪念册', 64, 298, { size: 32, weight: 800, color: T.title });

            // 双头像叠放卡片 + 发言占比条
            const L = { x: 64, y: Math.round(338 + extraH * 0.22), w: W - 128, h: 244 };
            fillBox(ctx, L.x, L.y, L.w, L.h, 30, T.card, T);
            drawAvatarCircle(ctx, names.p1, L.x + 98, L.y + 86, 52, images, T, T.accentStrong);
            drawAvatarCircle(ctx, names.p2, L.x + 198, L.y + 86, 52, images, T, T.accent2);
            pill(ctx, '×', L.x + 135, L.y + 69, { w: 34, h: 34, padX: 0, size: 20, bg: T.accentStrong, color: T.barOnAccent });
            text(ctx, `${names.p1.name} × ${names.p2.name}`, L.x + 282, L.y + 72, { size: 34, weight: 800, color: T.title, baseline: 'middle', maxWidth: L.w - 316 });
            text(ctx, `${meta.rangeLabel}`, L.x + 282, L.y + 114, { size: 20, color: T.muted, baseline: 'middle' });
            drawStackedBar(ctx, T, L.x + 32, L.y + 160, L.w - 64, 20, [
                { value: m1, color: T.accentStrong }, { value: m2, color: T.accent2 }
            ]);
            text(ctx, `${names.p1.name} ${fmt(m1)} 条（${(m1 / Math.max(1, m1 + m2) * 100).toFixed(1)}%）`, L.x + 32, L.y + 210, { size: 18, weight: 700, color: T.accent, baseline: 'middle' });
            text(ctx, `${names.p2.name} ${fmt(m2)} 条（${(m2 / Math.max(1, m1 + m2) * 100).toFixed(1)}%）`, L.x + L.w - 32, L.y + 210, { size: 18, weight: 700, color: T.accent2, align: 'right', baseline: 'middle' });

            // 大数字区
            const numOffset = Math.round(extraH * 0.46);
            const introY = 650 + numOffset;
            text(ctx, '这段时间，我们一共互发了', 64, introY, { size: 26, color: T.sub });
            const totalStr = fmt(totalMsg);
            const tSize = totalStr.length > 7 ? 96 : 126;
            const g = ctx.createLinearGradient(64, 0, 880, 0);
            g.addColorStop(0, T.accent);
            g.addColorStop(1, T.accent2);
            ctx.save();
            setFont(ctx, tSize, 800, true);
            ctx.fillStyle = g;
            ctx.fillText(totalStr, 60, introY + 134);
            const tw = ctx.measureText(totalStr).width;
            ctx.restore();
            text(ctx, '条', 68 + tw, introY + 134, { size: 40, weight: 800, color: T.title });

            // 底部三张统计卡（贴页脚上方，按 H 自适应）
            const chipsH = 132;
            const chipsY = H - 96 - 26 - chipsH;
            const replyMin = Number(inter.average_reply_time_minutes || 0);
            const chips = [
                { val: `${wanText(totalChars)}`, unit: '字', label: '累计聊天字数', color: T.accent },
                { val: `${fmt(data.period?.total_days || 0)}`, unit: '天', label: '有互动的日子', color: T.accent2 },
                { val: replyMin.toFixed(1), unit: '分', label: '平均回复间隔', color: T.palette[2] }
            ];
            const cw = (W - 128 - 36) / 3;
            chips.forEach((c, i) => {
                const x = 64 + i * (cw + 18);
                fillBox(ctx, x, chipsY, cw, chipsH, 24, T.card, T);
                text(ctx, c.label, x + 24, chipsY + 34, { size: 19, weight: 600, color: T.sub, baseline: 'middle' });
                text(ctx, c.val, x + 22, chipsY + 86, { size: 42, weight: 800, color: c.color, baseline: 'middle', numeric: true, maxWidth: cw - 96 });
                const vw = Math.min(textWidth(ctx, c.val, 42, 800, true), cw - 96);
                text(ctx, c.unit, x + 30 + vw, chipsY + 86, { size: 21, weight: 700, color: T.sub, baseline: 'middle' });
            });

            drawFooter(ctx, T, W, H, meta, 1);
        }

        function pageIndicatorText(meta) {
            return `${String(meta.cardNo || 1).padStart(2, '0')} / ${String(meta.cardTotal || 9).padStart(2, '0')}`;
        }

        function duoParticipants(ctx, T, meta, data, formatter, images, H) {
            drawBackground(ctx, T, W, H, 622);
            const bs = data.basic_stats || {};
            const u1s = bs.user1_stats || {}, u2s = bs.user2_stats || {};
            const names = duoNames(data, formatter);
            drawStandardHeader(ctx, T, W, 2, '对话双方', '我们各自的发言画像', '谁话更多、谁的句子更长，一目了然');

            const topY = 236, botY = H - 124;
            const gap = 22, cw = (W - 128 - gap) / 2;
            const cardH = Math.min(410, (botY - topY) * 0.48);
            [
                { info: names.u1, st: u1s, name: names.p1.name, p: names.p1, color: T.accent, platform: names.u1.platform },
                { info: names.u2, st: u2s, name: names.p2.name, p: names.p2, color: T.accent2, platform: names.u2.platform }
            ].forEach((it, i) => {
                const x = 64 + i * (cw + gap), y = topY;
                fillBox(ctx, x, y, cw, cardH, 28, T.card, T);
                drawAvatarCircle(ctx, it.p, x + 72, y + 72, 36, images, T, it.color);
                text(ctx, it.name, x + 126, y + 62, { size: 30, weight: 800, color: T.title, baseline: 'middle', maxWidth: cw - 150 });
                text(ctx, (it.platform === 'wechat' ? '微信' : it.platform === 'qq' ? 'QQ' : it.platform || ''), x + 126, y + 96, { size: 18, color: T.muted, baseline: 'middle' });
                const metrics = [
                    ['消息条数', `${fmt(it.st.message_count)} 条`],
                    ['累计字数', `${wanText(it.st.character_count || 0)} 字`],
                    ['平均句长', `${Number(it.st.avg_message_length || 0).toFixed(1)} 字`]
                ];
                metrics.forEach((m, mi) => {
                    const my = y + 166 + mi * 74;
                    fillBox(ctx, x + 26, my - 24, cw - 52, 56, 14, T.track, null, false);
                    text(ctx, m[0], x + 44, my + 4, { size: 20, color: T.sub, baseline: 'middle' });
                    text(ctx, m[1], x + cw - 44, my + 4, { size: 25, weight: 800, color: it.color, align: 'right', baseline: 'middle' });
                });
            });

            // 下方对比条
            const cb = { x: 64, y: topY + cardH + 24, w: W - 128, h: botY - (topY + cardH + 24) };
            fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 28, T.card, T);
            text(ctx, '谁更主动开口？', cb.x + 30, cb.y + 42, { size: 25, weight: 800, color: T.title, baseline: 'middle' });
            text(ctx, `发言条数比（${names.name1} : ${names.name2}）= ${bs.interaction_ratio ?? '-'}`, cb.x + cb.w - 30, cb.y + 42, { size: 19, weight: 700, color: T.accent, align: 'right', baseline: 'middle' });

            const comps = [
                { label: '消息数量对比', a: Number(u1s.message_count || 0), b: Number(u2s.message_count || 0), fmtFn: v => fmt(v) + ' 条' },
                { label: '文字字数对比', a: Number(u1s.character_count || 0), b: Number(u2s.character_count || 0), fmtFn: v => wanText(v) + ' 字' },
                { label: '平均句长对比', a: Number(u1s.avg_message_length || 0), b: Number(u2s.avg_message_length || 0), fmtFn: v => v.toFixed(1) + ' 字' }
            ];
            const rowArea = cb.h - 90;
            const rh = rowArea / comps.length;
            comps.forEach((c, i) => {
                const cy = cb.y + 78 + i * rh + rh / 2;
                const maxV = Math.max(c.a, c.b, 1);
                text(ctx, c.label, cb.x + 30, cy - 22, { size: 21, weight: 700, color: T.title, baseline: 'middle' });
                text(ctx, c.fmtFn(c.a), cb.x + 280, cy - 22, { size: 18, weight: 700, color: T.accent, baseline: 'middle' });
                text(ctx, c.fmtFn(c.b), cb.x + cb.w - 30, cy - 22, { size: 18, weight: 700, color: T.accent2, align: 'right', baseline: 'middle' });
                progressBar(ctx, cb.x + 30, cy + 8, cb.w * 0.46, 14, c.a / maxV, T.accentStrong, T.track);
                progressBar(ctx, cb.x + cb.w * 0.54, cy + 8, cb.w * 0.46 - 30, 14, c.b / maxV, T.accent2, T.track);
            });
            drawFooter(ctx, T, W, H, meta, 2);
        }

        function duoRhythm24(ctx, T, meta, data, images, H) {
            drawBackground(ctx, T, W, H, 633);
            const hourly = duoHourlyArray(data);
            const total = hourly.reduce((s, v) => s + v, 0) || 1;
            let peakH = 0, quietH = 0;
            hourly.forEach((v, i) => {
                if (v > hourly[peakH]) peakH = i;
                if (v < hourly[quietH]) quietH = i;
            });
            const night = hourly.slice(0, 6).reduce((s, v) => s + v, 0);
            const peakInfo = data.interaction_analysis?.peak_activity_hours || {};

            drawStandardHeader(ctx, T, W, 3, '共同作息', '我们的 24 小时聊天生物钟', `我们都有空聊天的时刻，往往藏在一天的曲线里`);
            const L = [
                { x: 64, y: 236, w: W - 128, h: (H - 124 - 236 - 22) - 180 },
                { x: 64, y: 0, w: W - 128, h: 180 }
            ];
            L[1].y = L[0].y + L[0].h + 22;
            const cb = L[0];
            fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 28, T.card, T);
            const padL = 62, padR = 28, padT = 58, padB = 58;
            const { box: lb } = drawLineArea(ctx, hourly, { x: cb.x, y: cb.y, w: cb.w, h: cb.h }, T.accentStrong, T, { padL, padR, padT, padB });
            for (let h = 0; h < 24; h += 3) {
                const x = lb.x + lb.w * (h / 23);
                text(ctx, `${pad2(h)}时`, x, cb.y + cb.h - 28, { size: 17, color: T.muted, align: 'center', baseline: 'middle' });
            }
            // 标出最高峰
            const maxV = Math.max(...hourly, 1);
            const px = lb.x + lb.w * (peakH / 23), py = lb.y + lb.h * (1 - hourly[peakH] / (maxV * 1.12));
            ctx.save();
            ctx.beginPath();
            ctx.arc(px, py, 10, 0, Math.PI * 2);
            ctx.fillStyle = T.accent2;
            ctx.fill();
            ctx.restore();

            const sb = L[1];
            const cards = [
                { label: '一天中最热闹时刻', val: `${pad2(peakH)}:00`, sub: `${fmt(hourly[peakH])} 条消息`, color: T.accent },
                { label: '深夜 0–6 点占比', val: `${(night / total * 100).toFixed(1)}%`, sub: `${wanText(night)} 条深夜消息`, color: T.title },
                { label: '双方各自峰值时段', val: `${peakInfo.user1 ?? '-'}时 / ${peakInfo.user2 ?? '-'}时`, sub: '左为我 · 右为对方', color: T.accent2 }
            ];
            const cw = (sb.w - 36) / 3;
            cards.forEach((c, i) => {
                const x = sb.x + i * (cw + 18);
                fillBox(ctx, x, sb.y, cw, sb.h, 24, T.card, T);
                text(ctx, c.label, x + 24, sb.y + sb.h * 0.26, { size: 19, weight: 600, color: T.sub, baseline: 'middle', maxWidth: cw - 48 });
                text(ctx, c.val, x + 24, sb.y + sb.h * 0.58, { size: c.val.length > 8 ? 34 : 42, weight: 800, color: c.color, baseline: 'middle', numeric: true, maxWidth: cw - 48 });
                text(ctx, c.sub, x + 24, sb.y + sb.h - 28, { size: 17, color: T.muted, baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 3);
        }

        function duoMonthly(ctx, T, meta, data, H) {
            drawBackground(ctx, T, W, H, 644);
            const monthly = duoMonthlyArray(data);
            drawStandardHeader(ctx, T, W, 4, '月份节奏', '我们的感情，哪个月最热烈？', '逐月消息量对比（无消息的月份也如实保留为 0）');
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            if (!monthly.length) {
                drawEmpty(ctx, T, box, '暂无月度数据');
                drawFooter(ctx, T, W, H, meta, 4);
                return;
            }
            const topCardH = Math.min(210, box.h * 0.25);
            const top1 = monthly.slice().sort((a, b) => b.count - a.count)[0];
            const avg = monthly.reduce((s, m) => s + m.count, 0) / monthly.length;
            const cards = [
                { label: '最热闹的月份', val: `${Number(top1.month.slice(5))}月`, sub: `${fmt(top1.count)} 条消息`, color: T.accent },
                { label: '月均消息量', val: wanText(Math.round(avg)), sub: `统计 ${monthly.length} 个月份`, color: T.accent2 },
                { label: '跨月坚持', val: `${monthly.filter(m => m.count > 0).length} 个月`, sub: '那些一直在联系的月份', color: T.palette[2] }
            ];
            const cw = (box.w - 36) / 3;
            cards.forEach((c, i) => {
                const x = box.x + i * (cw + 18);
                fillBox(ctx, x, box.y, cw, topCardH, 24, T.card, T);
                text(ctx, c.label, x + 24, box.y + 42, { size: 20, weight: 600, color: T.sub, baseline: 'middle' });
                text(ctx, c.val, x + 24, box.y + topCardH * 0.56, { size: 50, weight: 800, color: c.color, baseline: 'middle', numeric: true });
                text(ctx, c.sub, x + 24, box.y + topCardH - 34, { size: 18, color: T.muted, baseline: 'middle' });
            });
            const cb = { x: box.x, y: box.y + topCardH + 22, w: box.w, h: box.h - topCardH - 22 };
            fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 28, T.card, T);
            text(ctx, '逐月消息数', cb.x + 30, cb.y + 42, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            const maxIdx = monthly.reduce((bi, m, i) => (m.count > monthly[bi].count ? i : bi), 0);
            drawBarsVertical(ctx, monthly.map(m => `${Number(m.month.slice(5, 7))}月`), monthly.map(m => m.count), { x: cb.x + 20, y: cb.y + 66, w: cb.w - 40, h: cb.h - 84 }, T, { highlightIdx: maxIdx, showValues: true, maxBar: 52 });
            drawFooter(ctx, T, W, H, meta, 4);
        }

        function duoWeekday(ctx, T, meta, data, H) {
            drawBackground(ctx, T, W, H, 655);
            const wd = duoWeekdayArray(data);
            const total = wd.reduce((s, v) => s + v, 0) || 1;
            let best = 0, low = 0;
            wd.forEach((v, i) => { if (v > wd[best]) best = i; if (v < wd[low]) low = i; });
            drawStandardHeader(ctx, T, W, 5, '星期默契', `周${'一二三四五六日'[best]}，我们的话最多`, '一周的七天里，哪几天我们最聊得来？');
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            const chartH = box.h - 210;
            fillBox(ctx, box.x, box.y, box.w, chartH, 28, T.card, T);
            drawBarsVertical(ctx, WD_LABELS, wd, { x: box.x + 28, y: box.y + 70, w: box.w - 56, h: chartH - 90 }, T, { highlightIdx: best, showValues: true, highlightColor: T.accentStrong, maxBar: 68, valueFormat: v => wanText(v) });
            text(ctx, '各星期累计消息数（柱顶为缩写数值，单位：条）', box.x + 30, box.y + 38, { size: 18, color: T.muted, baseline: 'middle' });

            const sy = box.y + chartH + 22, sh = box.h - chartH - 22;
            const items = [
                { label: '最爱聊天日占比', val: `${(wd[best] / total * 100).toFixed(1)}%`, sub: `${WD_LABELS[best]} · ${fmt(wd[best])} 条` },
                { label: '一周日均', val: wanText(Math.round(total / 7)), sub: '把消息均匀分到 7 天' },
                { label: '最高 / 最低差', val: wd[low] ? `${(wd[best] / wd[low]).toFixed(1)}倍` : '-', sub: `${WD_LABELS[best]} 对比 ${WD_LABELS[low]}` }
            ];
            const cw = (box.w - 36) / 3;
            items.forEach((it, i) => {
                const x = box.x + i * (cw + 18);
                fillBox(ctx, x, sy, cw, sh, 24, T.card, T);
                text(ctx, it.label, x + 24, sy + sh * 0.28, { size: 19, weight: 600, color: T.sub, baseline: 'middle' });
                text(ctx, it.val, x + 24, sy + sh * 0.60, { size: 44, weight: 800, color: i === 0 ? T.accent : T.title, baseline: 'middle' });
                text(ctx, it.sub, x + 24, sy + sh - 28, { size: 17, color: T.muted, baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 5);
        }

        function duoInteraction(ctx, T, meta, data, formatter, H) {
            drawBackground(ctx, T, W, H, 666);
            const inter = data.interaction_analysis || {};
            const kw = data.keywords_analysis || {};
            const flow = inter.conversation_flow || [];
            drawStandardHeader(ctx, T, W, 6, '互动分析', '我们的回复速度与接话节奏', '平均回复间隔、样本量与连续接话的一段缩影');

            const topY = 236;
            const stats = [
                { label: '平均回复间隔', val: `${Number(inter.average_reply_time_minutes || 0).toFixed(1)}`, unit: '分钟', color: T.accent },
                { label: '回复间隔样本', val: wanText(inter.reply_time_samples || 0), unit: '次', color: T.accent2 },
                { label: '总文本长度', val: wanText(kw.total_text_length || 0), unit: '字', color: T.palette[2] },
                { label: '不重复词种数', val: fmt(kw.unique_words_count || 0), unit: '个', color: T.palette[3] }
            ];
            const cw4 = (W - 128 - 54) / 4;
            stats.forEach((s, i) => {
                const x = 64 + i * (cw4 + 18), h = 174;
                fillBox(ctx, x, topY, cw4, h, 24, T.card, T);
                text(ctx, s.label, x + 20, topY + 36, { size: 19, weight: 600, color: T.sub, baseline: 'middle' });
                text(ctx, s.val, x + 18, topY + 94, { size: 42, weight: 800, color: s.color, baseline: 'middle', maxWidth: cw4 - 72, numeric: true });
                const vw = Math.min(textWidth(ctx, s.val, 42, 800, true), cw4 - 72);
                text(ctx, s.unit, x + 26 + vw, topY + 94, { size: 20, weight: 700, color: T.sub, baseline: 'middle' });
                text(ctx, ['双方切换发言的平均间隔', '24小时内的有效回复样本', '双方文本字符累计', '共同词频去重后的规模'][i], x + 20, topY + h - 28, { size: 15, color: T.muted, baseline: 'middle', maxWidth: cw4 - 40 });
            });

            // 话轮彩带
            const rb = { x: 64, y: topY + 196, w: W - 128, h: H - 124 - (topY + 196) };
            fillBox(ctx, rb.x, rb.y, rb.w, rb.h, 28, T.card, T);
            text(ctx, '对话接力彩带', rb.x + 30, rb.y + 42, { size: 25, weight: 800, color: T.title, baseline: 'middle' });
            text(ctx, `对话片段采样 ${flow.length} 个发言回合`, rb.x + rb.w - 30, rb.y + 42, { size: 18, color: T.muted, align: 'right', baseline: 'middle' });

            if (flow.length) {
                let u1Sum = 0, u1N = 0, u2Sum = 0, u2N = 0, u1Max = 0, u2Max = 0;
                flow.forEach(f => {
                    const len = Number(f.turn_length || 1);
                    if (f.speaker_id === 'u1') { u1Sum += len; u1N++; u1Max = Math.max(u1Max, len); }
                    else if (f.speaker_id === 'u2') { u2Sum += len; u2N++; u2Max = Math.max(u2Max, len); }
                });
                const totalLen = flow.reduce((s, f) => s + Number(f.turn_length || 1), 0) || 1;
                const extraRb = Math.max(0, rb.h - 524);
                const rx = rb.x + 32, rw = rb.w - 64, ry = rb.y + 96 + extraRb * 0.3, rh = 66;
                ctx.save();
                rr(ctx, rx, ry, rw, rh, 18);
                ctx.clip();
                let cx = rx;
                flow.forEach(f => {
                    const w = rw * (Number(f.turn_length || 1) / totalLen);
                    ctx.fillStyle = f.speaker_id === 'u1' ? T.accentStrong : T.accent2;
                    ctx.fillRect(cx, ry, w + 0.6, rh);
                    cx += w;
                });
                ctx.restore();

                // 计算单行连发块分布条（按回合块而非消息条数）
                const bx = rb.x + 32, bw = rb.w - 64, by2 = ry + 112;
                const segW = bw / flow.length;
                flow.forEach((f, i) => {
                    fillBox(ctx, bx + i * segW, by2, Math.max(2, segW - 1), 40, 3, f.speaker_id === 'u1' ? T.accentStrong : T.accent2, null, false);
                });
                text(ctx, '上：按每次连续发言条数宽度    下：按发言回合顺序', rb.x + 32, by2 + 68, { size: 17, color: T.muted, baseline: 'middle' });

                const statsY = by2 + 104;
                const names = duoNames(data, formatter);
                text(ctx, `${names.p1.name}：平均每次连说 ${(u1Sum / Math.max(1, u1N)).toFixed(1)} 条 · 最多一次 ${u1Max} 条`, rb.x + 32, statsY, { size: 22, weight: 700, color: T.accent, baseline: 'middle' });
                text(ctx, `${names.p2.name}：平均每次连说 ${(u2Sum / Math.max(1, u2N)).toFixed(1)} 条 · 最多一次 ${u2Max} 条`, rb.x + 32, statsY + 42, { size: 22, weight: 700, color: T.accent2, baseline: 'middle' });
            } else {
                text(ctx, '暂无可绘制的对话回合数据', rb.x + rb.w / 2, rb.y + rb.h / 2, { size: 24, color: T.muted, align: 'center' });
            }
            drawFooter(ctx, T, W, H, meta, 6);
        }

        function duoStyle(ctx, T, meta, data, H) {
            drawBackground(ctx, T, W, H, 677);
            const bs = data.basic_stats || {};
            const types = normalizeTypes(bs.message_types || bs.type_distribution);
            const totalT = types.reduce((s, [, v]) => s + v, 0) || 1;
            drawStandardHeader(ctx, T, W, 7, '消息成分', '我们都用什么样的方式聊天？', '文字之外，图片、表情、引用与语音构成了相处的温度');

            const boxTop = 236, boxBot = H - 124;
            const pb = { x: 64, y: boxTop, w: W - 128, h: 168 };
            fillBox(ctx, pb.x, pb.y, pb.w, pb.h, 26, T.card, T);
            const plats = Object.entries(bs.platforms || {});
            text(ctx, '平台来源', pb.x + 28, pb.y + 38, { size: 22, weight: 800, color: T.title, baseline: 'middle' });
            const pTotal = plats.reduce((s, [, v]) => s + Number(v || 0), 0) || 1;
            if (plats.length) {
                drawStackedBar(ctx, T, pb.x + 28, pb.y + 70, pb.w - 56, 24, plats.map(([k, v], i) => ({ value: Number(v), color: k === 'wechat' ? '#16a34a' : k === 'qq' ? '#0284c7' : T.palette[i] })));
                plats.forEach(([k, v], i) => {
                    text(ctx, `${k === 'wechat' ? '微信' : k === 'qq' ? 'QQ' : k}：${fmt(v)} 条（${(Number(v) / pTotal * 100).toFixed(1)}%）`, pb.x + 28 + i * 390, pb.y + 126, { size: 20, weight: 700, color: T.sub, baseline: 'middle' });
                });
            } else {
                text(ctx, '暂无平台来源数据', pb.x + 28, pb.y + 112, { size: 20, color: T.muted, baseline: 'middle' });
            }

            const tb = { x: 64, y: pb.y + pb.h + 22, w: W - 128, h: boxBot - (pb.y + pb.h + 22) };
            fillBox(ctx, tb.x, tb.y, tb.w, tb.h, 28, T.card, T);
            text(ctx, '消息类型分布', tb.x + 30, tb.y + 42, { size: 24, weight: 800, color: T.title, baseline: 'middle' });
            const top = types.slice(0, 9).map(([label, val], i) => ({ label, value: val, color: T.palette[i % T.palette.length] }));
            const otherSum = types.slice(9).reduce((s, [, v]) => s + v, 0);
            if (otherSum > 0) top.push({ label: '其他类型', value: otherSum, color: T.muted });
            const maxV = Math.max(...top.map(x => x.value), 1);
            const rowH = Math.min(62, (tb.h - 100) / Math.max(1, top.length));
            top.forEach((it, i) => {
                const cy = tb.y + 82 + i * rowH + rowH / 2;
                ctx.save();
                ctx.beginPath();
                ctx.arc(tb.x + 40, cy, 7, 0, Math.PI * 2);
                ctx.fillStyle = it.color;
                ctx.fill();
                ctx.restore();
                text(ctx, it.label, tb.x + 58, cy, { size: 22, weight: 700, color: T.title, baseline: 'middle' });
                progressBar(ctx, tb.x + 196, cy - 7, tb.w - 470, 14, it.value / maxV, it.color, T.track);
                text(ctx, fmt(it.value), tb.x + tb.w - 150, cy, { size: 19, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
                text(ctx, `${(it.value / totalT * 100).toFixed(1)}%`, tb.x + tb.w - 30, cy, { size: 22, weight: 800, color: T.title, align: 'right', baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 7);
        }

        function duoWords(ctx, T, meta, data, H) {
            drawBackground(ctx, T, W, H, 688);
            const kw = data.keywords_analysis || {};
            const words = kw.shared_keywords || [];
            drawStandardHeader(ctx, T, W, 8, '共同语言', '属于我们的共同暗号', '两个人都反复提到的词，是这段关系独有的密码');

            const boxTop = 236, boxBot = H - 124;
            const cb = { x: 64, y: boxTop, w: W - 128, h: (boxBot - boxTop - 22) * 0.66 };
            fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 28, T.card, T);
            if (words.length) layoutWordCloud(ctx, words, { x: cb.x + 26, y: cb.y + 26, w: cb.w - 52, h: cb.h - 52 }, T);
            else text(ctx, '暂无共同高频词', W / 2, cb.y + cb.h / 2, { size: 26, color: T.muted, align: 'center' });

            const pb = { x: 64, y: cb.y + cb.h + 22, w: W - 128, h: boxBot - (cb.y + cb.h + 22) };
            fillBox(ctx, pb.x, pb.y, pb.w, pb.h, 28, T.card, T);
            text(ctx, '共同高频词 Top 8', pb.x + 28, pb.y + 38, { size: 23, weight: 800, color: T.title, baseline: 'middle' });
            const top8 = words.slice(0, 8);
            const colW = (pb.w - 80) / 2;
            const rowH = (pb.h - 80) / 4;
            top8.forEach((k, i) => {
                const col = Math.floor(i / 4), row = i % 4;
                const x = pb.x + 28 + col * (colW + 24);
                const cy = pb.y + 72 + row * rowH + rowH / 2;
                pill(ctx, String(i + 1), x, cy - 14, { w: 30, h: 28, padX: 0, size: 15, bg: T.soft, color: T.accent });
                text(ctx, String(k.word), x + 42, cy, { size: 22, weight: 700, color: T.title, baseline: 'middle', maxWidth: colW - 150 });
                text(ctx, `${fmt(k.frequency ?? k.count ?? k.weight)} 次`, x + colW, cy, { size: 19, weight: 700, color: T.accent, align: 'right', baseline: 'middle' });
            });
            drawFooter(ctx, T, W, H, meta, 8);
        }

        function duoMoments(ctx, T, meta, data, formatter, H) {
            drawBackground(ctx, T, W, H, 699);
            const bs = data.basic_stats || {};
            const inter = data.interaction_analysis || {};
            const kw = data.keywords_analysis || {};
            const monthly = duoMonthlyArray(data);
            const names = duoNames(data, formatter);
            drawStandardHeader(ctx, T, W, 9, '双人高光时刻', '这些瞬间，只属于我们', '聊天记录会静静躺在硬盘里，但当时的心动是真的');

            const topM = monthly.slice().sort((a, b) => b.count - a.count)[0];
            const topW = (kw.shared_keywords || []).slice().sort((a, b) => Number(b.frequency ?? b.count) - Number(a.frequency ?? a.count))[0];
            const peakH = (data.time_distribution?.hourly_distribution || []).reduce((bi, v, i, arr) => (Number(v) > Number(arr[bi] || 0) ? i : bi), 0);
            const records = [
                { big: topM ? `${Number(topM.month.slice(5))}月` : `${fmt(bs.total_messages)}`, unit: topM ? '' : '条', title: topM ? `最热的月份 · ${fmt(topM.count)} 条消息` : '我们的消息总量', sub: topM ? `那个月我们几乎每天都在分享生活` : '每一句都算数', color: T.palette[0] },
                { big: `${Number(inter.average_reply_time_minutes || 0).toFixed(1)}`, unit: '分', title: '平均回复间隔', sub: `基于 ${fmt(inter.reply_time_samples || 0)} 次真实回复计算`, color: T.palette[1] },
                { big: `${peakH}:00`, unit: '', title: '一天里最合拍的时段', sub: '当我说话时，你恰好在屏幕那头', color: T.palette[3] },
                { big: topW ? `「${topW.word}」` : `${wanText(kw.unique_words_count || 0)}`, unit: '', title: topW ? `出现 ${fmt(topW.frequency ?? topW.count ?? 0)} 次的共同高频词` : '我们共同用过的词汇量', sub: `${names.name1} 与 ${names.name2} 的语言交集`, color: T.palette[2] }
            ];

            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            const quoteH = 168;
            const rbH = box.h - quoteH - 22;
            const gap = 18, rh = (rbH - gap * 3) / 4;
            records.forEach((r, i) => {
                const y = box.y + i * (rh + gap);
                fillBox(ctx, box.x, y, box.w, rh, 26, T.card, T);
                fillBox(ctx, box.x + 22, y + 24, 8, rh - 48, 4, r.color, null, false);
                const leftW = 330;
                text(ctx, r.big, box.x + 48, y + rh / 2, { size: String(r.big).length > 6 ? 40 : 52, weight: 800, color: r.color, baseline: 'middle', maxWidth: leftW - 80 });
                if (r.unit) text(ctx, r.unit, box.x + leftW - 34, y + rh / 2 + 10, { size: 22, weight: 700, color: T.sub, baseline: 'middle' });
                text(ctx, r.title, box.x + leftW + 16, y + rh * 0.37, { size: 24, weight: 800, color: T.title, baseline: 'middle', maxWidth: box.w - leftW - 50 });
                text(ctx, r.sub, box.x + leftW + 16, y + rh * 0.72, { size: 19, color: T.muted, baseline: 'middle', maxWidth: box.w - leftW - 50 });
            });
            const qb = { x: box.x, y: box.y + rbH + 22, w: box.w, h: quoteH };
            fillBox(ctx, qb.x, qb.y, qb.w, qb.h, 26, hexAlpha(T.accentStrong, T.dark ? 0.24 : 0.12), T);
            text(ctx, `“${names.p1.name} × ${names.p2.name}，`, W / 2, qb.y + qb.h * 0.36, { size: 32, weight: 800, color: T.title, align: 'center', baseline: 'middle', maxWidth: qb.w - 60 });
            text(ctx, `把普通的日子，聊成了我们的故事。”`, W / 2, qb.y + qb.h * 0.70, { size: 30, weight: 800, color: T.accent, align: 'center', baseline: 'middle', maxWidth: qb.w - 60 });
            drawFooter(ctx, T, W, H, meta, 9);
        }

        function drawDuoHourlyTable(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, 711);
            drawStandardHeader(ctx, T, W, 0, '完整明细', '24 小时逐时消息明细', '双人报告时间分布中的全部 24 个小时');
            const hourly = duoHourlyArray(data);
            const total = hourly.reduce((s, v) => s + v, 0) || 1;
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            fillBox(ctx, box.x, box.y, box.w, box.h, 28, T.card, T);
            const colW = (box.w - 84) / 2;
            const build = arr => arr.map(([h, v]) => [`${pad2(h)}:00 – ${pad2(h + 1)}:00`, fmt(v), `${(v / total * 100).toFixed(1)}%`]);
            drawSimpleTable(ctx, box.x + 28, box.y + 26, colW, box.h - 52, ['时段', '消息数', '占比'], build(Array.from({ length: 12 }, (_, i) => [i, hourly[i]])), T, [0.50, 0.26, 0.24]);
            drawSimpleTable(ctx, box.x + 56 + colW, box.y + 26, colW, box.h - 52, ['时段', '消息数', '占比'], build(Array.from({ length: 12 }, (_, i) => [i + 12, hourly[i + 12]])), T, [0.50, 0.26, 0.24]);
            drawFooter(ctx, T, W, H, meta, 0);
        }

        function drawDuoMonthTable(ctx, T, meta, data, H, def) {
            drawBackground(ctx, T, W, H, 722);
            drawStandardHeader(ctx, T, W, 0, '完整明细', '双人月度分布明细表', '对应双人报告「时间分布」中的月度数据');
            const monthly = duoMonthlyArray(data);
            const total = monthly.reduce((s, m) => s + m.count, 0) || 1;
            const box = { x: 64, y: 236, w: W - 128, h: H - 124 - 236 };
            fillBox(ctx, box.x, box.y, box.w, box.h, 28, T.card, T);
            drawSimpleTable(ctx, box.x + 28, box.y + 26, box.w - 56, box.h - 52, ['月份', '消息数', '占全期比例', '日均消息'], monthly.slice(0, 24).map(m => {
                const d = parseDate(m.month + '-01');
                const days = d ? new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate() : 30;
                return [m.month, fmt(m.count), `${(m.count / total * 100).toFixed(1)}%`, (m.count / days).toFixed(1)];
            }), T, [0.22, 0.26, 0.26, 0.26]);
            drawFooter(ctx, T, W, H, meta, 0);
        }

        return { buildCatalog, renderExtra, renderDuo, duoBaseDefs };
    }
};
