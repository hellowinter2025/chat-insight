/*
 * 导出图片中心
 * 1. 朋友圈九图：Canvas 原生绘制 9 张独立设计卡片（方形 1:1 / 竖版 3:4，多主题、隐私脱敏、自定义文案）
 * 2. 区块 / 长图导出：基于本地 html2canvas 导出任意报告区块或整页长图
 * 所有资源本地化，零外部 CDN 依赖。
 */
(function () {
    'use strict';

    if (window.__REPORT_EXPORTER_LOADED__) return;
    window.__REPORT_EXPORTER_LOADED__ = true;

    const FONT_SERIF = '"Noto Serif SC","Source Han Serif SC","Songti SC",Georgia,serif';
    const FONT_TEXT = '"Noto Sans SC","Microsoft YaHei","PingFang SC","Hiragino Sans GB",system-ui,sans-serif';
    const FONT_NUM = '"Bahnschrift","Noto Sans SC","Segoe UI",Arial,sans-serif';
    const EMOJI_RE = /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}]/gu;
    function stripEmoji(str) {
        return String(str ?? '').replace(EMOJI_RE, '').replace(/\s{2,}/g, ' ').replace(/^[\s·|｜\-—]+|[\s·|｜\-—]+$/g, '').trim();
    }
    function drawHairline(ctx, T, x1, x2, y, color, lineWidth = 1) {
        ctx.save();
        ctx.strokeStyle = color || (T && T.divider) || 'rgba(0,0,0,.12)';
        ctx.lineWidth = lineWidth;
        ctx.beginPath();
        ctx.moveTo(Math.round(x1) + 0.5, Math.round(y) + 0.5);
        ctx.lineTo(Math.round(x2) + 0.5, Math.round(y) + 0.5);
        ctx.stroke();
        ctx.restore();
    }

    // 浅色主题在前（默认使用浅色），深色主题放在最后
    const THEMES = {
        editorial: {
            key: 'editorial', name: '宣纸墨韵', dark: false, swatch: 'linear-gradient(135deg,#faf7f0 58%,#d84326 58%)',
            bg: ['#faf7f0', '#faf7f0', '#faf7f0'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fffdf9', cardBorder: 'rgba(30,29,26,.10)', soft: 'rgba(216,67,38,.09)',
            solidCard: '#fffdf9', title: '#1e1d1a', text: '#2c2a26', sub: '#5c574e', muted: '#8b8478',
            accent: '#d84326', accent2: '#1f8a5b', accentStrong: '#d84326',
            palette: ['#d84326', '#1f8a5b', '#e59b16', '#2f73b8', '#8b52b5', '#6f9a2c', '#1b8f8a', '#d45d7c'],
            heat: ['#f1ede4', '#fce0c8', '#f9b384', '#f27d45', '#e05026', '#b53316'],
            gridLine: 'rgba(30,29,26,.07)', track: 'rgba(30,29,26,.08)', divider: 'rgba(30,29,26,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#8b8478', barOnAccent: '#ffffff'
        },
        ink: {
            key: 'ink', name: '青墨单色', dark: false, swatch: 'linear-gradient(135deg,#f4f5f0 58%,#0f6b52 58%)',
            bg: ['#f4f5f0', '#f4f5f0', '#f4f5f0'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fcfcf8', cardBorder: 'rgba(15,107,82,.12)', soft: 'rgba(15,107,82,.09)',
            solidCard: '#fcfcf8', title: '#15241e', text: '#23352d', sub: '#4e635a', muted: '#83938b',
            accent: '#0f6b52', accent2: '#c48424', accentStrong: '#0f6b52',
            palette: ['#0f6b52', '#2e8b6f', '#c48424', '#3f7f8c', '#6e9b7d', '#c9a052', '#264d40', '#7b9a8d'],
            heat: ['#e8efeb', '#cfe8dc', '#9fd2bc', '#5fb491', '#2b8e6b', '#0f6b52'],
            gridLine: 'rgba(21,36,30,.07)', track: 'rgba(21,36,30,.08)', divider: 'rgba(21,36,30,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#83938b', barOnAccent: '#ffffff'
        },
        cream: {
            key: 'cream', name: '暖陶米白', dark: false, swatch: 'linear-gradient(135deg,#fcf8ef 58%,#d96b1f 58%)',
            bg: ['#fcf8ef', '#fcf8ef', '#fcf8ef'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fffdf8', cardBorder: 'rgba(60,44,28,.10)', soft: 'rgba(217,107,31,.09)',
            solidCard: '#fffdf8', title: '#2a221a', text: '#3a3027', sub: '#6d5f52', muted: '#9b8d7f',
            accent: '#d96b1f', accent2: '#4d8549', accentStrong: '#d96b1f',
            palette: ['#d96b1f', '#4d8549', '#e3a71a', '#2f7fb8', '#b84d76', '#7c9a35', '#2b8c86', '#8c6242'],
            heat: ['#f3ede3', '#fde2c4', '#fbc188', '#f39647', '#df6d20', '#b04b0d'],
            gridLine: 'rgba(60,44,28,.07)', track: 'rgba(60,44,28,.08)', divider: 'rgba(60,44,28,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#9b8d7f', barOnAccent: '#ffffff'
        },
        ocean: {
            key: 'ocean', name: '蔚蓝档案', dark: false, swatch: 'linear-gradient(135deg,#f2f6fa 58%,#1f6fb2 58%)',
            bg: ['#f2f6fa', '#f2f6fa', '#f2f6fa'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fbfdff', cardBorder: 'rgba(31,111,178,.11)', soft: 'rgba(31,111,178,.09)',
            solidCard: '#fbfdff', title: '#1b2c3b', text: '#263c4f', sub: '#516c82', muted: '#8499aa',
            accent: '#1f6fb2', accent2: '#e08a1e', accentStrong: '#1f6fb2',
            palette: ['#1f6fb2', '#3d9ad6', '#e08a1e', '#1e9e8a', '#7a5cc2', '#d95b4f', '#264b6e', '#7c95ab'],
            heat: ['#e8eef4', '#d1e5f6', '#9ccaf0', '#5ea6e0', '#2c80c4', '#1f5f94'],
            gridLine: 'rgba(27,44,59,.07)', track: 'rgba(27,44,59,.08)', divider: 'rgba(27,44,59,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#8499aa', barOnAccent: '#ffffff'
        },
        lavender: {
            key: 'lavender', name: '紫罗兰笔记', dark: false, swatch: 'linear-gradient(135deg,#f8f5fb 58%,#7d47b0 58%)',
            bg: ['#f8f5fb', '#f8f5fb', '#f8f5fb'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fefcff', cardBorder: 'rgba(125,71,176,.11)', soft: 'rgba(125,71,176,.09)',
            solidCard: '#fefcff', title: '#291f33', text: '#3b2f47', sub: '#695b77', muted: '#9b8ea8',
            accent: '#7d47b0', accent2: '#1f8f78', accentStrong: '#7d47b0',
            palette: ['#7d47b0', '#1f8f78', '#e0911a', '#3d74c4', '#d4547e', '#7da02c', '#4a3d5c', '#b394cf'],
            heat: ['#eeeaf2', '#e8d9f6', '#d0b0eb', '#ad7fd6', '#8b4fbd', '#652d91'],
            gridLine: 'rgba(41,31,51,.07)', track: 'rgba(41,31,51,.08)', divider: 'rgba(41,31,51,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#9b8ea8', barOnAccent: '#ffffff'
        },
        sakura: {
            key: 'sakura', name: '胭脂白桃', dark: false, swatch: 'linear-gradient(135deg,#fdf5f6 58%,#d43d5c 58%)',
            bg: ['#fdf5f6', '#fdf5f6', '#fdf5f6'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fffbfc', cardBorder: 'rgba(212,61,92,.11)', soft: 'rgba(212,61,92,.09)',
            solidCard: '#fffbfc', title: '#2f1d22', text: '#422b31', sub: '#7a5862', muted: '#ab8e96',
            accent: '#d43d5c', accent2: '#2d8a68', accentStrong: '#d43d5c',
            palette: ['#d43d5c', '#2d8a68', '#e59b16', '#3b7ec4', '#9a4fb5', '#7d9b2e', '#4a3740', '#e88ca0'],
            heat: ['#f4ebec', '#fce0e5', '#f7b3c2', '#ec788f', '#d94763', '#a8233f'],
            gridLine: 'rgba(47,29,34,.07)', track: 'rgba(47,29,34,.08)', divider: 'rgba(47,29,34,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#ab8e96', barOnAccent: '#ffffff'
        },
        mint: {
            key: 'mint', name: '青翠山野', dark: false, swatch: 'linear-gradient(135deg,#f3f8f3 58%,#1f8552 58%)',
            bg: ['#f3f8f3', '#f3f8f3', '#f3f8f3'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fbfdf9', cardBorder: 'rgba(31,133,82,.11)', soft: 'rgba(31,133,82,.09)',
            solidCard: '#fbfdf9', title: '#192b20', text: '#253c2d', sub: '#506f5c', muted: '#869c8e',
            accent: '#1f8552', accent2: '#e09112', accentStrong: '#1f8552',
            palette: ['#1f8552', '#3ea36f', '#e09112', '#2b82b8', '#c65d3b', '#8cb02a', '#266b52', '#86b895'],
            heat: ['#e9f0ea', '#d0ebd7', '#9fd8b1', '#62be80', '#2f9d5b', '#166b40'],
            gridLine: 'rgba(25,43,32,.07)', track: 'rgba(25,43,32,.08)', divider: 'rgba(25,43,32,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#869c8e', barOnAccent: '#ffffff'
        },
        matcha: {
            key: 'matcha', name: '橄榄茶席', dark: false, swatch: 'linear-gradient(135deg,#f8f8ee 58%,#6c8f1e 58%)',
            bg: ['#f8f8ee', '#f8f8ee', '#f8f8ee'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fdfdf6', cardBorder: 'rgba(108,143,30,.12)', soft: 'rgba(108,143,30,.11)',
            solidCard: '#fdfdf6', title: '#252b18', text: '#363e24', sub: '#636c4d', muted: '#959b7c',
            accent: '#6c8f1e', accent2: '#d4652a', accentStrong: '#5d7d17',
            palette: ['#6c8f1e', '#d4652a', '#e0ac18', '#2b8f88', '#8a5aa8', '#4b7fc4', '#3c4724', '#9db35a'],
            heat: ['#eeefe2', '#e4efc2', '#c7df88', '#9fc44d', '#7ba327', '#587816'],
            gridLine: 'rgba(37,43,24,.07)', track: 'rgba(37,43,24,.08)', divider: 'rgba(37,43,24,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#959b7c', barOnAccent: '#ffffff'
        },
        butter: {
            key: 'butter', name: '蜂蜡黄铜', dark: false, swatch: 'linear-gradient(135deg,#fbf7ec 58%,#d48c0b 58%)',
            bg: ['#fbf7ec', '#fbf7ec', '#fbf7ec'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#fffdf7', cardBorder: 'rgba(212,140,11,.12)', soft: 'rgba(212,140,11,.11)',
            solidCard: '#fffdf7', title: '#2c2415', text: '#3e331e', sub: '#6f6044', muted: '#a39171',
            accent: '#d48c0b', accent2: '#1f7f73', accentStrong: '#b87607',
            palette: ['#d48c0b', '#1f7f73', '#d94f2b', '#2e76bd', '#8c54a8', '#7a9926', '#4a3b1c', '#e6b84c'],
            heat: ['#f3efe2', '#fae8bc', '#f4cf73', '#eab43c', '#d48c0b', '#a46805'],
            gridLine: 'rgba(44,36,21,.07)', track: 'rgba(44,36,21,.08)', divider: 'rgba(44,36,21,.15)',
            shadow: 'rgba(0,0,0,0)', footerText: '#a39171', barOnAccent: '#ffffff'
        },
        aurora: {
            key: 'aurora', name: '松烟暖墨', dark: true, swatch: 'linear-gradient(135deg,#1d1e1b 58%,#f07b52 58%)',
            bg: ['#1d1e1b', '#1d1e1b', '#1d1e1b'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#262724', cardBorder: 'rgba(245,242,234,.10)', soft: 'rgba(240,123,82,.16)',
            solidCard: '#262724', title: '#f5f2ea', text: '#e8e4da', sub: '#bcb7ab', muted: '#948f85',
            accent: '#f07b52', accent2: '#4cc79e', accentStrong: '#f07b52',
            palette: ['#f07b52', '#4cc79e', '#f2c14e', '#62b6f2', '#c792ec', '#a6d65c', '#f3ede0', '#e599ad'],
            heat: ['#2a2b27', '#473228', '#784830', '#b35e38', '#e57e4b', '#ffad80'],
            gridLine: 'rgba(245,242,234,.08)', track: 'rgba(245,242,234,.10)', divider: 'rgba(245,242,234,.16)',
            shadow: 'rgba(0,0,0,0)', footerText: '#948f85', barOnAccent: '#1d1e1b'
        },
        midnight: {
            key: 'midnight', name: '深海蓝调', dark: true, swatch: 'linear-gradient(135deg,#171e26 58%,#5cb3f5 58%)',
            bg: ['#171e26', '#171e26', '#171e26'], blobs: ['rgba(0,0,0,0)', 'rgba(0,0,0,0)', 'rgba(0,0,0,0)'],
            ring: 'rgba(0,0,0,0)', dot: 'rgba(0,0,0,0)',
            card: '#1f2934', cardBorder: 'rgba(236,239,242,.10)', soft: 'rgba(92,179,245,.15)',
            solidCard: '#1f2934', title: '#f0f4f8', text: '#e2e9f1', sub: '#b6c6d6', muted: '#8fa1b3',
            accent: '#5cb3f5', accent2: '#f0b45a', accentStrong: '#5cb3f5',
            palette: ['#5cb3f5', '#45d0b8', '#f0b45a', '#a995f5', '#f27d93', '#a3d660', '#eef4fa', '#85a4c2'],
            heat: ['#212d3a', '#244763', '#2f6b95', '#3f93cc', '#5cb3f5', '#a6dbff'],
            gridLine: 'rgba(236,239,242,.08)', track: 'rgba(236,239,242,.10)', divider: 'rgba(236,239,242,.16)',
            shadow: 'rgba(0,0,0,0)', footerText: '#8fa1b3', barOnAccent: '#171e26'
        }
    };

    const CARD_DEFS = [
        { id: 'cover', name: '封面 · 年度名片', file: '01_封面_年度聊天名片.png' },
        { id: 'overview', name: '数据总览', file: '02_数字里的这一年.png' },
        { id: 'calendar', name: '全年聊天日历', file: '03_全年聊天热力日历.png' },
        { id: 'friends', name: '聊天搭子 Top10', file: '04_我的聊天搭子Top10.png' },
        { id: 'rhythm24', name: '24小时作息', file: '05_我的24小时作息.png' },
        { id: 'seasons', name: '月份与星期节奏', file: '06_月份与星期的节奏.png' },
        { id: 'style', name: '聊天成分与风格', file: '07_我的聊天成分表.png' },
        { id: 'words', name: '高频词云', file: '08_年度关键词与口头禅.png' },
        { id: 'moments', name: '高光时刻', file: '09_年度高光时刻.png' }
    ];

    // ------------------------------------------------------------ 工具函数
    function fmt(n) { return Number(n || 0).toLocaleString('zh-CN'); }
    function escapeHtml(value) {
        return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }
    function wanText(n, digits = 1) {
        const v = Number(n || 0);
        if (Math.abs(v) >= 10000) return (v / 10000).toFixed(digits) + '万';
        return fmt(Math.round(v));
    }
    function shortAxis(n) {
        const v = Number(n || 0);
        if (v >= 10000) return (v / 10000).toFixed(1) + 'w';
        if (v >= 1000) return (v / 1000).toFixed(1).replace(/\.0$/, '') + 'k';
        return String(Math.round(v));
    }
    function parseDate(str) {
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(str || ''));
        return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
    }
    function isoKey(d) {
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    }
    function mulberry32(seed) {
        let a = seed >>> 0;
        return function () {
            a |= 0; a = (a + 0x6D2B79F5) | 0;
            let t = Math.imul(a ^ (a >>> 15), 1 | a);
            t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
            return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
    }
    function fontStr(size, weight = 400, numeric = false, serif = false) {
        const family = serif ? FONT_SERIF : (numeric ? FONT_NUM : FONT_TEXT);
        return `${weight} ${Math.round(size * 10) / 10}px ${family}`;
    }
    function setFont(ctx, size, weight = 400, numeric = false, serif = false) {
        ctx.font = fontStr(size, weight, numeric, serif);
    }
    function fitText(ctx, str, maxWidth) {
        const s = String(str ?? '');
        if (ctx.measureText(s).width <= maxWidth) return s;
        let lo = 0, hi = s.length;
        while (lo < hi) {
            const mid = Math.ceil((lo + hi) / 2);
            if (ctx.measureText(s.slice(0, mid) + '…').width <= maxWidth) lo = mid;
            else hi = mid - 1;
        }
        return s.slice(0, Math.max(0, lo)) + '…';
    }
    function rr(ctx, x, y, w, h, r) {
        const rad = Math.max(0, Math.min(r, Math.abs(w) / 2, Math.abs(h) / 2));
        ctx.beginPath();
        ctx.moveTo(x + rad, y);
        ctx.arcTo(x + w, y, x + w, y + h, rad);
        ctx.arcTo(x + w, y + h, x, y + h, rad);
        ctx.arcTo(x, y + h, x, y, rad);
        ctx.arcTo(x, y, x + w, y, rad);
        ctx.closePath();
    }
    function fillBox(ctx, x, y, w, h, r, fill, T, withShadow = true) {
        const radius = h < 32 ? Math.min(r, 3, h / 2) : (r >= 14 ? 8 : Math.min(r, 8));
        ctx.save();
        rr(ctx, x, y, w, h, Math.max(0, radius));
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.restore();
        if (T && T.cardBorder && fill !== 'none') {
            ctx.save();
            rr(ctx, x, y, w, h, Math.max(0, radius));
            ctx.strokeStyle = T.cardBorder;
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.restore();
        }
    }
    function text(ctx, str, x, y, opts = {}) {
        ctx.save();
        setFont(ctx, opts.size || 26, opts.weight || 400, Boolean(opts.numeric), Boolean(opts.serif));
        if (opts.tracking) ctx.letterSpacing = `${opts.tracking}px`;
        ctx.fillStyle = opts.color || '#000';
        ctx.textAlign = opts.align || 'left';
        ctx.textBaseline = opts.baseline || 'alphabetic';
        const value = opts.maxWidth ? fitText(ctx, str, opts.maxWidth) : String(str ?? '');
        ctx.fillText(value, x, y);
        ctx.restore();
    }
    function textWidth(ctx, str, size, weight = 400, numeric = false, serif = false, tracking = 0) {
        ctx.save();
        setFont(ctx, size, weight, numeric, serif);
        if (tracking) ctx.letterSpacing = `${tracking}px`;
        const w = ctx.measureText(String(str)).width;
        ctx.restore();
        return w;
    }
    function pill(ctx, label, x, y, opts = {}) {
        const size = opts.size || 21;
        const padX = opts.padX || 18;
        const h = opts.h || (size + 18);
        const tw = textWidth(ctx, label, size, opts.weight || 700);
        const dotSpace = opts.dot ? 18 : 0;
        const w = opts.w || (tw + padX * 2 + dotSpace);
        ctx.save();
        rr(ctx, x, y, w, h, h / 2);
        ctx.fillStyle = opts.bg || 'rgba(255,255,255,.12)';
        ctx.fill();
        ctx.restore();
        if (opts.dot) {
            ctx.save();
            ctx.beginPath();
            ctx.arc(x + padX + 5, y + h / 2, 5, 0, Math.PI * 2);
            ctx.fillStyle = opts.dot;
            ctx.fill();
            ctx.restore();
        }
        text(ctx, label, x + padX + dotSpace, y + h / 2, { size, weight: opts.weight || 700, color: opts.color || '#fff', baseline: 'middle', numeric: Boolean(opts.numeric) });
        return w;
    }
    function progressBar(ctx, x, y, w, h, ratio, color, track) {
        ctx.save();
        rr(ctx, x, y, w, h, Math.min(3, h / 2));
        ctx.fillStyle = track;
        ctx.fill();
        const fw = ratio > 0 ? Math.min(w, Math.max(2, w * Math.min(1, ratio))) : 0;
        if (fw > 0) {
            rr(ctx, x, y, fw, h, Math.min(3, h / 2));
            ctx.fillStyle = color;
            ctx.fill();
        }
        ctx.restore();
    }
    // 布局列：h 为基础/最小高度，flex 参与分配剩余空间（受 maxH 限制）；无 key 的弹性项充当间距
    function columnLayout(top, bottom, items) {
        const heights = items.map(it => it.h || 0);
        const totalAvailable = Math.max(0, bottom - top);
        let spare = totalAvailable - heights.reduce((s, v) => s + v, 0);
        const flexible = items.map((it, i) => ({ it, i })).filter(x => x.it.flex);
        for (let pass = 0; pass < 4 && spare > 0.5 && flexible.length; pass++) {
            const active = flexible.filter(x => heights[x.i] < (x.it.maxH || Infinity) - 0.01);
            const totalW = active.reduce((s, x) => s + x.it.flex, 0);
            if (totalW <= 0) break;
            let used = 0;
            active.forEach(x => {
                const cap = (x.it.maxH || Infinity) - heights[x.i];
                const add = Math.max(0, Math.min(cap, spare * (x.it.flex / totalW)));
                heights[x.i] += add;
                used += add;
            });
            spare -= used;
            if (used < 0.5) break;
        }
        if (spare < 0) {
            // 空间不足时压缩弹性块（不裁小于基础高度的一半）
            let over = -spare;
            for (let pass = 0; pass < 3 && over > 0.5; pass++) {
                const shrinkables = flexible.filter(x => x.it.key && heights[x.i] > (x.it.h || 80) * 0.5);
                const totalH = shrinkables.reduce((s, x) => s + heights[x.i], 0);
                if (totalH <= 0) break;
                let cutSum = 0;
                shrinkables.forEach(x => {
                    const cut = Math.min(heights[x.i] * 0.3, over * (heights[x.i] / totalH));
                    heights[x.i] -= cut;
                    cutSum += cut;
                });
                over -= cutSum;
            }
        }
        let y = top;
        const out = {};
        items.forEach((it, i) => {
            const h = heights[i];
            if (it.key) out[it.key] = { x: 64, y, w: 1080 - 128, h };
            y += h;
        });
        return out;
    }

    const dotPatternTileCache = new Map();
    function getDotPattern(ctx, color) {
        let tile = dotPatternTileCache.get(color);
        if (!tile) {
            tile = document.createElement('canvas');
            tile.width = 38;
            tile.height = 38;
            const tctx = tile.getContext('2d');
            tctx.fillStyle = color;
            tctx.fillRect(20, 20, 2, 2);
            dotPatternTileCache.set(color, tile);
        }
        return ctx.createPattern(tile, 'repeat');
    }

    function drawBackground(ctx, T, W, H, seed = 7) {
        ctx.save();
        ctx.fillStyle = Array.isArray(T.bg) ? T.bg[0] : (T.bg || '#f7f4ee');
        ctx.fillRect(0, 0, W, H);
        ctx.strokeStyle = T.cardBorder || T.divider;
        ctx.lineWidth = 1;
        ctx.strokeRect(24.5, 24.5, W - 49, H - 49);
        ctx.restore();
    }

    const currentRenderScope = { text: '' };

    function isGroupReportData(data) {
        return Boolean(data && (data.report_type === 'group' || (data.group_info && data.member_rankings)));
    }

    function scopeNoteForCard(data, def, meta) {
        const id = def.id || '';
        const key = def.extKey || '';
        if ((meta && meta.isGroup) || def.kind === 'group' || isGroupReportData(data)) {
            const ge = getGroupExt();
            if (ge && typeof ge.scopeNote === 'function') return ge.scopeNote(data, def);
            return `口径：仅统计所选群在报告期内的正常聊天消息（不含系统提示，不按80人小群过滤）；群昵称优先`;
        }
        const ga = data.group_analysis || {};
        const th = Number(ga.threshold || 80);
        const excl = ga.excluded_other_messages != null ? `（已排除大群他人 ${wanText(ga.excluded_other_messages)} 条）` : '';
        const mainShort = `主口径：私聊全算＋群里我发全算＋≤${th}人小群发言${excl}`;
        if (meta.isDuo || def.kind === 'duo') {
            if (id === 'aiAnalysis') return '口径：AI 解读基于双方私聊报告摘要与文本样本由大模型生成，属归纳性解读；基础数据仅来自该双人私聊会话';
            if (id === 'dWords') return '口径：仅双方一对一私聊的文本与引用回复，清洗链接/占位符并去停用词后分词；词频为分词次数而非原句匹配数';
            if (id === 'dInteraction' || id === 'dParticipants') return '口径：仅双方一对一私聊；平均回复间隔取相邻反向发言且间隔<24小时的样本（双向合计均值）';
            if (id === 'dStyle') return '口径：仅双方一对一私聊；消息成分按原始类型标签统计，文本长度仅计 text/reply 消息字符数（含标点）';
            if (id === 'dHourlyTable') return '口径：仅你与对方的一对一私聊消息，按 0–23 点本地小时汇总条数（双方收发合计）';
            if (id === 'dMonthTable') return '口径：仅你与对方的一对一私聊消息，按自然月汇总条数（双方收发合计）';
            return '口径：仅你与对方的一对一私聊会话，双方全部消息计入（不含任何群聊消息）';
        }
        if (id === 'groupWater') return `口径：水群模块统计全部群原始消息（含>${th}人大群他人，不受主口径过滤）；水群浓度=我在所有群发言÷我的全部发言`;
        if (id === 'groupLurk') return `口径：基于全部群原始消息；仅统计>${th}人大群且群内消息≥100条者，按我在群内发言占比（我发÷群总消息）升序`;
        if (def.kind === 'base') {
            const map = {
                cover: '口径：消息总数为主口径计入条数；「我写下」字数仅计我发出的文本/回复/转发字符（含标点，非文本计0），不含收到字数',
                overview: '口径：条数/平台按计入消息（私聊双方+我群发言+小群）；好友按私聊显示名去重；字数含标点非文本计0，句长仅计文本/回复',
                calendar: `口径：计入口径内消息按自然日（本地时区）统计；色深按全年每日条数分位划分；连续天数按自然日不间断计算`,
                friends: '口径：仅一对一私聊会话（不含群聊，不受群规模规则影响）；总条数为双方收发合计，发/收分别指我发出与对方发来',
                rhythm24: `口径：计入口径内全部消息（含我群发言与小群他人）按本地小时汇总；深夜占比指 00:00–05:59 消息条数占比`,
                seasons: `口径：计入口径内全部消息（含群聊我发与小群他人）按自然月与星期汇总；数值与柱高均为消息条数`,
                style: '口径：句长仅计文本与引用回复消息（图片/表情/语音等不计入句长，字符含标点）；成分表按计入口径全部消息类型统计',
                words: '口径：仅文本/引用回复经清洗、去停用词后分词（超约100万字符均匀抽样）；左列仅我发，右列含私聊对方与小群他人',
                moments: '口径：单日峰值按计入口径日汇总；连续互动（相邻≤30分钟）与回复速度（反向间隔<24小时）仅统计一对一私聊'
            };
            return map[def.baseKey || id] || mainShort;
        }
        // 扩展榜单与专题卡
        if (key === 'rows') {
            const rowScope = {
                sentRank: '口径：仅一对一私聊，按我主动发出的私聊条数降序；行内「总互动」为双方合计条数（不含群消息）',
                receivedRank: '口径：仅一对一私聊，按对方发给我的私聊条数降序（不含群消息，不受80人群规则影响）',
                wordRank: '口径：仅一对一私聊，按双方合计字数（我发+对方，文本/回复/转发字符含标点）降序，非仅我发的字数',
                highRatio: '口径：仅一对一私聊，我发占比=我发条数÷双方总条数；仅统计双方合计超过 150 条的好友，按占比降序（小样本不计入）；同一人 QQ/微信已合并',
                highReceiveRatio: '口径：仅一对一私聊，对方发占比=对方发条数÷双方总条数；仅统计双方合计超过 150 条的好友，按占比降序（小样本不计入）；同一人 QQ/微信已合并',
                lowRatio: '口径：仅一对一私聊，按我发占比升序（对方占比更高）；未设最低消息数门槛，注意极小样本',
                groupRank: `口径：按主口径计入的群消息统计（我发全算+≤${th}人小群他人发言，不含大群他人）；字数含标点`,
                interactMore: '口径：仅一对一私聊，按双方总互动条数降序（接续核心卡「聊天搭子」Top 20 之后的排名）',
                monthFriends: '口径：仅一对一私聊；取每个自然月内双方互动总条数最高的好友（仅展示有私聊互动的月份）',
                hourFriends: '口径：仅一对一私聊；跨全部日期汇总每个小时（0–23点）的互动条数，取该小时最多的好友',
                dailyFriends: '口径：仅一对一私聊；取各自然日双方互动总条数最高的好友（最多列报告内记录的60个日期）',
                myReplyRank: '口径：仅一对一私聊，相邻反向发言且间隔在 0–24 小时内计为一次我的有效回复；按平均间隔升序，无最低样本门槛',
                friendReplyRank: '口径：仅一对一私聊，相邻反向发言且间隔在 0–24 小时内计为一次对方有效回复；按平均间隔升序，无最低样本门槛',
                burstRank: '口径：仅一对一私聊，相邻消息间隔≤30分钟视为同一段连续对话，按该好友单段最大条数降序'
            };
            for (const prefix of Object.keys(rowScope)) {
                if (id === prefix || id.startsWith(prefix + '_')) return rowScope[prefix];
            }
            return mainShort;
        }
        const extScope = {
            directionPlatform: `口径：消息条数与收发字数均按主口径统计（不含>${th}人大群他人发言）；我发字数仅计我发出的文本/回复/转发字符，非文本计0`,
            hourlyDetail: `口径：计入口径内消息按本地小时（0–23点）汇总；「我发送」含所有群我发，「我接收」含小群他人、不含大群他人`,
            weeklyMonthly: `口径：计入口径内消息按 ISO 周（周一至周日）与自然月汇总；首末周或末月不足整周/整月时条数偏低属正常`,
            lengthDetail: '口径：句长与极值仅统计文本与引用回复（text/reply）消息的正文字符数（含标点、字母、数字），图片/表情/语音等不参与',
            monthTable: `口径：计入口径内消息按自然月汇总（最多列出24个月）；占比=当月计入条数÷全部计入月份条数合计`,
            cloudExtra: id === 'cloudSent'
                ? '口径：仅我发出的文本与引用回复（私聊+所有群），清洗后去停用词分词（超约100万字符均匀抽样）；词频为抽样分词次数'
                : `口径：统计他人发来的文本与引用回复（含私聊对方与≤${th}人小群成员，不含大群他人），清洗分词并均匀抽样；词频为分词次数`,
            aiAnalysis: '口径：AI 解读基于报告统计摘要与文本样本由大模型生成，属于归纳性解读，非精确统计指标；基础数据同主口径',
            dHourlyTable: '口径：仅双方一对一私聊消息，按 0–23 点本地小时汇总条数（双方收发合计）',
            dMonthTable: '口径：仅双方一对一私聊消息，按自然月汇总条数（双方收发合计）'
        };
        return extScope[def.extKey] || extScope[id] || mainShort;
    }

    function drawFooter(ctx, T, W, H, meta, cardNo) {
        const no = currentRenderPage.no || meta.cardNo || cardNo || 1;
        const total = currentRenderPage.total || meta.cardTotal || 9;
        drawHairline(ctx, T, 64, W - 64, H - 104, T.divider, 1);
        const scopeStr = currentRenderScope.text || (meta.isGroup
            ? '口径：仅所选群报告期内的正常消息（不含系统提示）；群昵称优先'
            : (meta.isDuo
                ? '口径：仅你与对方的一对一私聊会话，双方消息全部计入（不含群聊）'
                : '口径：私聊全算＋群里我发的全算＋≤80人小群他人发言；字数按字符计（含标点）'));
        text(ctx, scopeStr, 64, H - 78, { size: 13.5, weight: 400, color: T.footerText, baseline: 'middle', maxWidth: W - 128 });
        const footY = H - 40;
        text(ctx, `${meta.rangeLabel}  ·  ${meta.isGroup ? '群聊年度报告' : (meta.isDuo ? '双人聊天报告' : '年度聊天报告')}`, 64, footY, { size: 14.5, weight: 400, color: T.sub, baseline: 'middle', maxWidth: W - 360, tracking: 0.5 });
        const pageStr = `${String(no).padStart(2, '0')} / ${String(total).padStart(2, '0')}`;
        if (meta.signature) {
            text(ctx, meta.signature, W - 64, footY, { size: 15, weight: 500, color: T.sub, align: 'right', baseline: 'middle', maxWidth: 360 });
        } else {
            text(ctx, pageStr, W - 64, footY, { size: 15.5, weight: 500, color: T.sub, align: 'right', baseline: 'middle', serif: true, tracking: 1 });
        }
    }

    const currentRenderPage = { no: 0, total: 9 };
    function pageIndicator() {
        const no = currentRenderPage.no || 1;
        const total = currentRenderPage.total || 9;
        return `${String(no).padStart(2, '0')} / ${String(total).padStart(2, '0')}`;
    }

    function drawStandardHeader(ctx, T, W, cardNo, tag, title, subtitle) {
        ctx.save();
        ctx.fillStyle = T.accent;
        ctx.fillRect(64, 50, 24, 3);
        ctx.restore();
        text(ctx, stripEmoji(tag) || '年度报告', 100, 52, { size: 14.5, weight: 500, color: T.accent, baseline: 'middle', tracking: 3, maxWidth: 520 });
        text(ctx, pageIndicator(), W - 64, 53, { size: 16, weight: 500, color: T.muted, align: 'right', baseline: 'middle', serif: true, tracking: 1.2 });
        text(ctx, stripEmoji(title), 64, 128, { size: 46, weight: 600, color: T.title, baseline: 'alphabetic', maxWidth: W - 128, serif: true, tracking: 0.8 });
        if (subtitle) text(ctx, stripEmoji(subtitle), 64, 174, { size: 19, weight: 400, color: T.sub, baseline: 'alphabetic', maxWidth: W - 128 });
        drawHairline(ctx, T, 64, W - 64, 207, T.divider, 1);
    }

    // ------------------------------------------------------------ 头像与隐私映射
    const AVATAR_COLORS = ['#d84326', '#1f8a5b', '#e59b16', '#2f73b8', '#8b52b5', '#6f9a2c', '#1b8f8a', '#d45d7c'];

    let userDirectoryCache = null;
    let userDirectoryPromise = null;

    function buildUserLookup(users) {
        const byId = new Map(), byName = new Map(), byNick = new Map(), byIdent = new Map();
        (Array.isArray(users) ? users : []).forEach(u => {
            if (!u || u.id == null) return;
            const uid = Number(u.id);
            if (!Number.isFinite(uid)) return;
            byId.set(uid, u);
            const rn = String(u.real_name || '').trim();
            const nk = String(u.nickname || '').trim();
            const idf = String(u.identifier || '').trim();
            // /api/users 已按消息数降序，同名时优先保留互动最多的用户
            if (rn && !byName.has(rn)) byName.set(rn, u);
            if (nk && !byNick.has(nk)) byNick.set(nk, u);
            if (idf && !byIdent.has(idf)) byIdent.set(idf, u);
        });
        return { users: Array.isArray(users) ? users : [], byId, byName, byNick, byIdent };
    }

    function loadUserDirectory() {
        if (userDirectoryCache) return Promise.resolve(userDirectoryCache);
        if (userDirectoryPromise) return userDirectoryPromise;
        userDirectoryPromise = fetch('/api/users', { credentials: 'same-origin' })
            .then(r => (r.ok ? r.json() : []))
            .then(list => {
                const users = Array.isArray(list) ? list : (Array.isArray(list?.users) ? list.users : []);
                userDirectoryCache = buildUserLookup(users);
                return userDirectoryCache;
            })
            .catch(() => {
                userDirectoryCache = buildUserLookup([]);
                return userDirectoryCache;
            })
            .finally(() => { userDirectoryPromise = null; });
        return userDirectoryPromise;
    }

    function createPersonFormatter(mode, meta, reportData, directory) {
        const map = new Map();
        const fav = reportData?.friend_avatars || {};
        const dir = directory || buildUserLookup([]);
        let counter = 0;

        function resolveUser(raw, avatar, userId) {
            if (raw === '我' || raw === 'self') return null;
            const uidNum = Number(userId);
            if (userId != null && userId !== '' && Number.isFinite(uidNum) && uidNum > 0 && dir.byId.has(uidNum)) {
                return dir.byId.get(uidNum);
            }
            if (typeof userId === 'string' && userId && !/^\d+$/.test(userId) && dir.byIdent.has(userId)) {
                return dir.byIdent.get(userId);
            }
            const avMatch = String(avatar || '').match(/\/api\/users\/(\d+)\/avatar/);
            if (avMatch && dir.byId.has(Number(avMatch[1]))) return dir.byId.get(Number(avMatch[1]));
            const favUid = Number(fav[raw]?.user_id);
            if (Number.isFinite(favUid) && favUid > 0 && dir.byId.has(favUid)) return dir.byId.get(favUid);
            return dir.byName.get(raw) || dir.byNick.get(raw) || null;
        }

        return function personInfo(name, avatar, userId) {
            const raw = String(name || '未知').trim() || '未知';
            if (!map.has(raw)) {
                const idx = counter++;
                const letter = idx < 26 ? String.fromCharCode(65 + idx) : String.fromCharCode(65 + (idx % 26)) + Math.floor(idx / 26 + 1);
                map.set(raw, { letter, color: AVATAR_COLORS[idx % AVATAR_COLORS.length], code: `好友${letter}` });
            }
            const rec = map.get(raw);
            const u = resolveUser(raw, avatar, userId);
            let displayName = raw;
            if (mode !== 'mask' && meta.nameMode !== 'real_name' && u) {
                const nick = String(u.nickname || '').trim();
                if (nick) displayName = nick;
                else if (u.is_group_chat && String(u.real_name || '').startsWith('群聊')) {
                    displayName = String(u.real_name).slice(2).trim() || raw;
                }
            }
            const resolvedUid = u?.id || (Number(userId) > 0 ? Number(userId) : null) || fav[raw]?.user_id || null;
            // 优先走本地代理头像，避免外链防盗链/CORS 导致加载失败退回占位符
            const proxyAvatar = resolvedUid ? `/api/users/${encodeURIComponent(resolvedUid)}/avatar` : '';
            const url = proxyAvatar || (avatar || '') || '';
            if (mode === 'mask') {
                return { name: rec.code, avatarChar: rec.letter, avatar: '', color: rec.color };
            }
            if (mode === 'initial') {
                return { name: displayName, avatarChar: displayName.slice(0, 1), avatar: '', color: rec.color };
            }
            return { name: displayName, avatarChar: displayName.slice(0, 1), avatar: url, color: rec.color };
        };
    }

    function collectAvatarUrls(data, formatter) {
        const urls = new Set();
        const add = (name, avatar, uid) => {
            const p = formatter(name, avatar, uid);
            if (p.avatar) urls.add(p.avatar);
        };
        const social = data.social_analysis || {};
        ['rankings', 'by_sent', 'by_received', 'by_words', 'high_send_ratio', 'high_receive_ratio', 'low_send_ratio'].forEach(k => {
            (social[k] || []).forEach(r => add(r.friend_name, r.avatar, r.user_id));
        });
        (social.group_rankings || []).forEach(r => {
            const url = r.avatar || (r.user_id ? `/api/users/${encodeURIComponent(r.user_id)}/avatar` : '');
            if (url) urls.add(url);
        });
        const best = data.deep_statistics?.best_friends || {};
        ['daily', 'monthly', 'hourly'].forEach(k => (best[k] || []).forEach(r => add(r.friend_name, r.avatar, r.user_id)));
        const rt = data.deep_statistics?.reply_time || {};
        ['my_reply', 'friend_reply'].forEach(k => ((rt[k]?.ranking) || []).forEach(r => add(r.friend_name, r.avatar, r.user_id)));
        (data.deep_statistics?.conversation?.burst_rankings || []).forEach(r => add(r.friend_name, r.avatar, r.user_id));
        (social.group_rankings || []).forEach(r => {
            const uid = r.user_id;
            if (uid) urls.add(`/api/users/${encodeURIComponent(uid)}/avatar`);
        });
        const ga = data.group_analysis || {};
        ['my_top_groups', 'lurk_top_groups'].forEach(k => {
            (ga[k] || []).forEach(r => add(r.group_name, r.avatar, r.user_id));
        });
        return Array.from(urls).slice(0, 450);
    }

    const avatarCache = new Map(); // url -> Promise<ImageBitmap|HTMLImageElement|null>

    function loadOneAvatar(url, timeoutMs = 4500) {
        if (avatarCache.has(url)) return avatarCache.get(url);
        const task = (async () => {
            const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
            const timer = setTimeout(() => { try { ctrl && ctrl.abort(); } catch (_) {} }, timeoutMs);
            try {
                const resp = await fetch(url, { credentials: 'same-origin', signal: ctrl ? ctrl.signal : undefined });
                if (!resp.ok || resp.status === 204) return null;
                const blob = await resp.blob();
                if (!blob || !blob.size || (blob.type && blob.type.indexOf('image/') !== 0)) return null;
                if (typeof createImageBitmap === 'function') {
                    try {
                        // 在工作线程中解码头像，不阻塞主线程绘制；且不会污染画布
                        return await createImageBitmap(blob);
                    } catch (_) {}
                }
                const objUrl = URL.createObjectURL(blob);
                try {
                    return await new Promise(resolve => {
                        const img = new Image();
                        const done = (ok) => resolve(ok ? img : null);
                        img.onload = () => done(true);
                        img.onerror = () => done(false);
                        img.src = objUrl;
                    });
                } finally {
                    setTimeout(() => { try { URL.revokeObjectURL(objUrl); } catch (_) {} }, 30000);
                }
            } catch (_) {
                return null;
            } finally {
                clearTimeout(timer);
            }
        })();
        avatarCache.set(url, task);
        // 失败结果只缓存 60 秒：避免同一批导出反复卡超时，又保留稍后重试能力
        task.then(val => {
            if (!val) setTimeout(() => { if (avatarCache.get(url) === task) avatarCache.delete(url); }, 60000);
        });
        return task;
    }

    async function loadImageMap(urls, timeoutMs = 4500) {
        const map = new Map();
        if (!urls || !urls.length) return map;
        const results = await Promise.all(urls.map(u => loadOneAvatar(u, timeoutMs)));
        urls.forEach((u, i) => { if (results[i]) map.set(u, results[i]); });
        return map;
    }

    // 基于 MessageChannel 的宏任务让出（每次独立通道，避免并发 worker 互相覆盖回调导致死锁）
    function yieldToUI() {
        if (typeof MessageChannel === 'undefined') return new Promise(r => setTimeout(r, 0));
        return new Promise(resolve => {
            const ch = new MessageChannel();
            ch.port1.onmessage = () => {
                try { ch.port1.close(); ch.port2.close(); } catch (_) {}
                resolve();
            };
            ch.port2.postMessage(0);
        });
    }

    function drawAvatarCircle(ctx, p, cx, cy, r, images, T, ringColor) {
        const img = p.avatar && images.get(p.avatar);
        ctx.save();
        if (ringColor) {
            ctx.beginPath();
            ctx.arc(cx, cy, r + 3, 0, Math.PI * 2);
            ctx.fillStyle = ringColor;
            ctx.fill();
        }
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.closePath();
        ctx.clip();
        if (img) {
            const side = Math.min(img.naturalWidth || img.width, img.naturalHeight || img.height) || 1;
            const sx = ((img.naturalWidth || img.width) - side) / 2;
            const sy = ((img.naturalHeight || img.height) - side) / 2;
            ctx.drawImage(img, sx, sy, side, side, cx - r, cy - r, r * 2, r * 2);
        } else {
            ctx.fillStyle = p.color || AVATAR_COLORS[0];
            ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
            setFont(ctx, r * 0.92, 800, /^[A-Za-z0-9]+$/.test(p.avatarChar));
            ctx.fillStyle = '#ffffff';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(p.avatarChar || '?', cx, cy + r * 0.05);
        }
        ctx.restore();
    }

    // ------------------------------------------------------------ 图表绘制
    function drawLineArea(ctx, values, box, color, T, opts = {}) {
        const { x, y, w, h } = box;
        const padL = opts.padL ?? 58, padR = opts.padR ?? 20, padT = opts.padT ?? 44, padB = opts.padB ?? 40;
        const pw = w - padL - padR, ph = h - padT - padB;
        const maxV = Math.max(...values.map(v => Number(v) || 0), 1) * 1.12;
        ctx.save();
        // 网格线 + Y 轴标签
        for (let i = 0; i <= 4; i++) {
            const gy = y + padT + ph * (1 - i / 4);
            ctx.strokeStyle = T.gridLine;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(x + padL, gy);
            ctx.lineTo(x + padL + pw, gy);
            ctx.stroke();
            text(ctx, shortAxis(maxV * i / 4), x + padL - 12, gy, { size: 13.5, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
        }
        const n = values.length;
        const px = i => x + padL + (n <= 1 ? pw / 2 : (pw * i / (n - 1)));
        const py = v => y + padT + ph * (1 - (Number(v) || 0) / maxV);
        const pts = values.map((v, i) => ({ x: px(i), y: py(v) }));

        // 渐变面积
        if (pts.length > 1) {
            // Catmull-Rom 转三次贝塞尔（穿过每个数据点，峰值圆点正好落在曲线上）
            const traceCurve = () => {
                ctx.beginPath();
                ctx.moveTo(pts[0].x, pts[0].y);
                for (let i = 0; i < pts.length - 1; i++) {
                    const p0 = pts[Math.max(0, i - 1)];
                    const p1 = pts[i];
                    const p2 = pts[i + 1];
                    const p3 = pts[Math.min(pts.length - 1, i + 2)];
                    const c1x = p1.x + (p2.x - p0.x) / 6;
                    const c1y = Math.max(y + padT, Math.min(y + padT + ph, p1.y + (p2.y - p0.y) / 6));
                    const c2x = p2.x - (p3.x - p1.x) / 6;
                    const c2y = Math.max(y + padT, Math.min(y + padT + ph, p2.y - (p3.y - p1.y) / 6));
                    ctx.bezierCurveTo(c1x, c1y, c2x, c2y, p2.x, p2.y);
                }
            };
            ctx.save();
            traceCurve();
            ctx.lineTo(pts[pts.length - 1].x, y + padT + ph);
            ctx.lineTo(pts[0].x, y + padT + ph);
            ctx.closePath();
            const ag = ctx.createLinearGradient(0, y + padT, 0, y + padT + ph);
            ag.addColorStop(0, opts.fillTop || hexAlpha(color, T.dark ? 0.26 : 0.14));
            ag.addColorStop(1, opts.fillBottom || hexAlpha(color, 0.0));
            ctx.fillStyle = ag;
            ctx.fill();

            traceCurve();
            ctx.strokeStyle = color;
            ctx.lineWidth = 3;
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            ctx.stroke();
            ctx.restore();
        }
        ctx.restore();
        return { pts, box: { x: x + padL, y: y + padT, w: pw, h: ph }, maxV };
    }

    function hexAlpha(hex, alpha) {
        const m = /^#([0-9a-f]{6})$/i.exec(hex);
        if (!m) return hex;
        const n = parseInt(m[1], 16);
        return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
    }

    function drawBarsVertical(ctx, labels, values, box, T, opts = {}) {
        const { x, y, w, h } = box;
        const padB = opts.padB ?? 46, padT = opts.padT ?? 44, padX = opts.padX ?? 8;
        const pw = w - padX * 2, ph = h - padT - padB;
        const n = values.length || 1;
        const maxV = Math.max(...values.map(v => Number(v) || 0), 1);
        const slot = pw / n;
        const barW = Math.min(opts.maxBar || 40, slot * 0.56);
        const highlightIdx = opts.highlightIdx ?? -1;
        for (let i = 0; i < n; i++) {
            const v = Number(values[i]) || 0;
            const bh = Math.max(v > 0 ? 3 : 0, ph * (v / maxV));
            const bx = x + padX + slot * i + (slot - barW) / 2;
            const by = y + padT + ph - bh;
            const isHi = i === highlightIdx;
            const color = opts.colors ? opts.colors[i % opts.colors.length] : (isHi ? (opts.highlightColor || T.accentStrong) : (opts.barColor || hexAlpha(T.accentStrong, 0.68)));
            fillBox(ctx, bx, by, barW, bh, 3, color, null, false);
            if (opts.showValues) {
                const lbl = opts.valueFormat ? opts.valueFormat(v) : shortAxis(v);
                text(ctx, lbl, bx + barW / 2, by - 11, { size: opts.valueSize || 15, weight: isHi ? 600 : 400, color: isHi ? T.accent : T.muted, align: 'center', numeric: true });
            }
            text(ctx, labels[i], x + padX + slot * i + slot / 2, y + padT + ph + 22, { size: opts.labelSize || 16, weight: isHi ? 600 : 400, color: isHi ? T.title : T.sub, align: 'center', baseline: 'middle' });
        }
        drawHairline(ctx, T, x + padX, x + padX + pw, y + padT + ph, T.divider, 1);
    }

    // ------------------------------------------------------------ 词云排版
    function layoutWordCloud(ctx, words, box, T) {
        const cleaned = [];
        const seen = new Set();
        (words || []).forEach(item => {
            const w = String(item?.word || item?.name || '').trim();
            if (w.length < 1 || w.length > 9) return;
            if (/^\d+$/.test(w) || /^[A-Za-z0-9]{10,}$/.test(w) || w.includes('&#')) return;
            const key = w.toLowerCase();
            if (seen.has(key)) return;
            seen.add(key);
            cleaned.push({ word: w, weight: Number(item.frequency ?? item.count ?? item.weight ?? 1) || 1 });
        });
        const top = cleaned.slice(0, 40);
        if (!top.length) return [];
        const maxW = Math.max(...top.map(x => x.weight), 1);
        const minW = Math.max(1, Math.min(...top.map(x => x.weight)));
        const baseUnit = Math.max(0.6, Math.min(box.w / 780, box.h / 480));
        const placed = [];
        const cx0 = box.x + box.w / 2, cy0 = box.y + box.h / 2;
        const cloudColors = [T.accent, T.accent2, T.palette[2] || T.accent, T.palette[3] || T.accent2, T.palette[4] || T.accent, T.palette[5] || T.accent2, T.title, T.palette[6] || T.accent];

        top.forEach((item, index) => {
            const ratio = Math.max(0, (Math.log(item.weight + 1) - Math.log(minW)) / Math.max(0.001, Math.log(maxW + 1) - Math.log(minW)));
            let size = (22 + ratio * 44 + (index === 0 ? 12 : 0)) * baseUnit;
            let success = false;
            const useSerif = index < 10;
            for (let shrink = 0; shrink < 5 && !success; shrink++) {
                for (let i = 0; i < 1600 && !success; i++) {
                    const t = i * 0.23 + index * 1.7;
                    const r = i * 0.56 * baseUnit;
                    const x = cx0 + r * Math.cos(t) * 1.32;
                    const y = cy0 + r * Math.sin(t) * 0.8;
                    setFont(ctx, size, index < 6 ? 700 : 500, false, useSerif);
                    const tw = ctx.measureText(item.word).width;
                    const bw = tw + 22 * baseUnit, bh = size * 1.42;
                    const halfW = bw / 2, halfH = bh / 2;
                    if (x - halfW < box.x || x + halfW > box.x + box.w || y - halfH < box.y || y + halfH > box.y + box.h) continue;
                    let overlap = false;
                    for (const p of placed) {
                        if (Math.abs(x - p.x) < (halfW + p.halfW) && Math.abs(y - p.y) < (halfH + p.halfH)) { overlap = true; break; }
                    }
                    if (overlap) continue;
                    placed.push({ ...item, x, y, size, angle: 0, halfW, halfH, color: cloudColors[index % cloudColors.length], weightNum: index < 6 ? 700 : 500, serif: useSerif });
                    success = true;
                }
                size *= 0.8;
            }
        });
        placed.slice().sort((a, b) => b.size - a.size).forEach(p => {
            ctx.save();
            setFont(ctx, p.size, p.weightNum, false, p.serif);
            ctx.fillStyle = p.color;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(p.word, p.x, p.y);
            ctx.restore();
        });
        return placed;
    }

    // ------------------------------------------------------------ 指标汇总
    function buildMeta(data, options) {
        const period = data.period || {};
        const daily = data.time_analysis?.daily_distribution || [];
        const dates = (Array.isArray(daily)
            ? daily.map(d => String(d?.date || '').slice(0, 10))
            : (daily && typeof daily === 'object' ? Object.keys(daily).map(k => String(k).slice(0, 10)) : [])
        ).filter(Boolean).sort();
        const startStr = period.start_date || dates[0] || '2026-01-01';
        const endStr = period.end_date || dates[dates.length - 1] || startStr;
        const s = parseDate(startStr) || new Date(2026, 0, 1);
        const e = parseDate(endStr) || s;
        const sameYear = s.getFullYear() === e.getFullYear();
        const rangeDays = Math.max(1, Math.round((e - s) / 86400000) + 1);
        const yearLabel = sameYear ? String(s.getFullYear()) : `${s.getFullYear()}–${e.getFullYear()}`;
        const rangeLabel = `${s.getFullYear()}.${String(s.getMonth() + 1).padStart(2, '0')}.${String(s.getDate()).padStart(2, '0')} – ${e.getFullYear()}.${String(e.getMonth() + 1).padStart(2, '0')}.${String(e.getDate()).padStart(2, '0')}`;
        const shortRange = sameYear
            ? `${String(s.getMonth() + 1).padStart(2, '0')}.${String(s.getDate()).padStart(2, '0')} — ${String(e.getMonth() + 1).padStart(2, '0')}.${String(e.getDate()).padStart(2, '0')}`
            : `${s.getMonth() + 1}月${s.getDate()}日 — ${e.getMonth() + 1}月${e.getDate()}日`;
        const isDuo = data.report_type === 'duo' || Boolean(data.participants);
        const isGroup = !isDuo && isGroupReportData(data);
        const rawLimit = Number(data.parameters?.ranking_limit || 20);
        const rankLimit = Math.min(100, Math.max(1, Number.isFinite(rawLimit) ? rawLimit : 20));
        return {
            title: options.title || (isGroup ? '群聊年度报告' : (isDuo ? (rangeDays >= 330 ? `${yearLabel} 我们的聊天报告` : '我们的聊天报告') : (rangeDays >= 330 ? `${s.getFullYear()} 年度聊天报告` : '我的聊天报告'))),
            signature: options.signature || '',
            yearLabel,
            rangeDays,
            rangeLabel,
            shortRange,
            start: s,
            end: e,
            startStr,
            endStr,
            isDuo,
            isGroup,
            rankLimit,
            fullMode: options.catalogMode === 'full',
            privacy: options.privacy || 'real',
            nameMode: options.nameMode || 'nickname'
        };
    }

    const TYPE_LABELS = {
        text: '文本', reply: '引用回复', quote: '引用回复', image: '图片', emoji: '表情', face: '表情',
        voice: '语音', record: '语音', audio: '语音', video: '视频', link: '链接', file: '文件',
        hongbao: '红包', miniprogram: '小程序', live: '直播', appmsg: '应用消息', voip: '音视频通话',
        chatrecord: '聊天记录', forward: '聊天记录', card: '名片', location: '位置',
        system: '系统消息', other: '其他', unknown: '其他'
    };
    const KNOWN_TYPE_ZH = new Set(Object.values(TYPE_LABELS));
    const TYPE_PALETTE = ['#d84326', '#1f8a5b', '#e59b16', '#2f73b8', '#8b52b5', '#6f9a2c', '#1b8f8a', '#c9773f', '#5a6db3'];
    const TYPE_OTHER_COLOR = '#b0a798';

    function canonicalTypeLabel(key) {
        const k = String(key || '').trim().toLowerCase();
        if (/^type_\d+$/.test(k) || !k || k === 'null') return '其他';
        if (TYPE_LABELS[k]) return TYPE_LABELS[k];
        const raw = String(key).trim();
        return KNOWN_TYPE_ZH.has(raw) ? raw : '其他';
    }

    function normalizeTypes(raw) {
        const merged = {};
        Object.entries(raw || {}).forEach(([k, v]) => {
            const lbl = canonicalTypeLabel(k);
            merged[lbl] = (merged[lbl] || 0) + (Number(v) || 0);
        });
        return Object.entries(merged).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
    }

    function buildTypeBreakdown(raw, maxSlices = 10) {
        const pairs = normalizeTypes(raw);
        const total = pairs.reduce((s, p) => s + p[1], 0);
        let items = pairs;
        if (pairs.length > maxSlices) {
            let head = pairs.slice(0, maxSlices - 1);
            const rest = pairs.slice(maxSlices - 1);
            let otherVal = 0;
            head = head.filter(([k, v]) => { if (k === '其他') { otherVal += v; return false; } return true; });
            rest.forEach(([, v]) => { otherVal += v; });
            items = [...head, ['其他', otherVal]].filter(p => p[1] > 0);
        } else {
            const idx = pairs.findIndex(p => p[0] === '其他');
            if (idx >= 0 && idx !== pairs.length - 1) {
                items = [...pairs.slice(0, idx), ...pairs.slice(idx + 1), pairs[idx]];
            }
        }
        return { items, total: total || 1 };
    }

    function typeColor(index, label) {
        return label === '其他' ? TYPE_OTHER_COLOR : TYPE_PALETTE[index % TYPE_PALETTE.length];
    }

    function buildPieEntries(raw, maxSlices = 10) {
        return buildTypeBreakdown(raw, maxSlices).items.map(([label, value], i) => ({
            label, value, color: typeColor(i, label)
        }));
    }

    // ============================================================
    // 个人年度报告 · 编辑杂志风卡片（Noto Serif 衬线标题/大数字 + Noto Sans 正文，细分割线网格）
    // ============================================================
    function drawCover(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 11);
        const bs = data.basic_stats || {};
        const deep = data.deep_statistics || {};
        const top = (data.social_analysis?.rankings || [])[0];
        const dailyList = (data.time_analysis?.daily_distribution || []).map(d => String(d?.date || '').slice(0, 10)).filter(Boolean).sort();
        let computedStreak = 0, run = 0, prevD = null;
        dailyList.forEach(ds => {
            const d = parseDate(ds);
            if (prevD && d && Math.round((d - prevD) / 86400000) === 1) run += 1; else run = 1;
            if (run > computedStreak) computedStreak = run;
            prevD = d;
        });
        const hasStreak = Number(deep.activity?.longest_active_streak_days || 0) > 0 || computedStreak > 0;
        const longestStreak = Number(deep.activity?.longest_active_streak_days || 0) || computedStreak || Number(bs.active_days || 0);

        // 刊头：英文小标 + 粗细双线
        ctx.save();
        ctx.fillStyle = T.accent;
        ctx.fillRect(64, 48, 24, 3);
        ctx.restore();
        text(ctx, 'ANNUAL CHAT REPORT', 100, 50, { size: 14, weight: 600, color: T.accent, baseline: 'middle', tracking: 3.5, maxWidth: 460 });
        text(ctx, meta.rangeLabel, W - 64, 50, { size: 14, color: T.muted, align: 'right', baseline: 'middle', tracking: 0.5 });
        ctx.save();
        ctx.fillStyle = T.title;
        ctx.fillRect(64, 76, W - 128, 2.5);
        ctx.restore();
        drawHairline(ctx, T, 64, W - 64, 84, T.divider, 1);

        // 年份 + 刊名（衬线，字重 500，拒绝粗黑挤压）
        const yearSize = meta.yearLabel.length <= 4 ? 108 : 68;
        text(ctx, meta.yearLabel, 62, 218, { size: yearSize, weight: 500, color: T.title, baseline: 'alphabetic', serif: true, tracking: 1 });
        const yw = textWidth(ctx, meta.yearLabel, yearSize, 500, false, true, 1);
        const infoX = 64 + yw + 30;
        ctx.save();
        ctx.strokeStyle = T.divider;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(infoX - 15, 128);
        ctx.lineTo(infoX - 15, 214);
        ctx.stroke();
        ctx.restore();
        text(ctx, '年度聊天报告', infoX, 158, { size: 26, weight: 600, color: T.title, baseline: 'middle', serif: true, tracking: 2 });
        text(ctx, meta.rangeDays >= 330 ? '一年的对话，值得被认真翻阅' : '这一阶段，对话框里留下的痕迹', infoX, 198, { size: 15, color: T.muted, baseline: 'middle', maxWidth: Math.max(180, W - 64 - infoX) });

        // 导语 + 主数字
        text(ctx, '这一年，对话框里一共留下了', 64, 286, { size: 20, weight: 400, color: T.sub, baseline: 'middle' });
        const total = Number(bs.total_messages || 0);
        const totalStr = fmt(total);
        const totalSize = totalStr.length > 9 ? 104 : 128;
        text(ctx, totalStr, 62, 404, { size: totalSize, weight: 500, color: T.accent, baseline: 'alphabetic', serif: true, tracking: 0.5 });
        const tw = textWidth(ctx, totalStr, totalSize, 500, false, true, 0.5);
        text(ctx, '条消息', 64 + tw + 20, 404, { size: 25, weight: 500, color: T.title, baseline: 'alphabetic', serif: true });

        const pfCount = Number(bs.private_friends_count ?? bs.friends_count ?? 0);
        const gsCount = Number(bs.group_sessions_count || 0);
        text(ctx, `我写下约 ${wanText(bs.sent_words ?? bs.total_words)} 字 · 私聊好友 ${fmt(pfCount)} 位 · 活跃群聊 ${fmt(gsCount)} 个`, 64, 452, { size: 18, color: T.sub, baseline: 'middle', maxWidth: W - 128 });

        const L = columnLayout(498, H - 126, [
            { key: 'top1', h: 122, maxH: 170, flex: 1 },
            { h: 34 },
            { key: 'chips', h: 172, maxH: 236, flex: 1 },
            { flex: 0.5 }
        ]);

        // TOP1：上下细线构成的开放式横栏
        const b1 = L.top1;
        drawHairline(ctx, T, b1.x, b1.x + b1.w, b1.y, T.divider, 1);
        drawHairline(ctx, T, b1.x, b1.x + b1.w, b1.y + b1.h, T.divider, 1);
        if (top) {
            const p = formatter(top.friend_name, top.avatar, top.user_id);
            const cy = b1.y + b1.h / 2;
            text(ctx, '年度私聊互动 TOP 1', b1.x + 2, b1.y + 30, { size: 13.5, weight: 600, color: T.accent, baseline: 'middle', tracking: 2 });
            drawAvatarCircle(ctx, p, b1.x + 30, cy + 12, 27, images, T);
            text(ctx, p.name, b1.x + 70, cy + 12, { size: 27, weight: 600, color: T.title, baseline: 'middle', serif: true, maxWidth: b1.w - 470 });
            text(ctx, fmt(top.message_count), b1.x + b1.w - 74, cy + 10, { size: 34, weight: 500, color: T.accent, align: 'right', baseline: 'middle', serif: true });
            text(ctx, '条', b1.x + b1.w, cy + 10, { size: 17, color: T.sub, align: 'right', baseline: 'middle' });
            text(ctx, `累计聊天 ${wanText(top.word_count || 0)} 字`, b1.x + b1.w, b1.y + 30, { size: 13.5, color: T.muted, align: 'right', baseline: 'middle' });
        } else {
            text(ctx, '私聊互动数据', b1.x + 4, b1.y + b1.h / 2, { size: 20, color: T.sub, baseline: 'middle', serif: true });
        }

        // 三栏核心数字：竖向细线分栏，无卡片盒子
        const b2 = L.chips;
        const cw3 = b2.w / 3;
        const sentW = Number(bs.sent_words ?? bs.total_words ?? 0);
        const chips = [
            { val: wanText(sentW), label: '我的发言字数', sub: `精确计 ${fmt(sentW)} 字`, color: T.accent },
            { val: `${fmt(bs.active_days)} 天`, label: '有消息的日子', sub: `报告期共 ${meta.rangeDays} 天`, color: T.accent2 },
            { val: `${fmt(longestStreak)} 天`, label: hasStreak ? '最长连续聊天' : '有消息的日子', sub: hasStreak ? '一天接一天的坚持' : '按活跃日期统计', color: T.palette[2] }
        ];
        chips.forEach((c, i) => {
            const x = b2.x + i * cw3 + (i > 0 ? 28 : 0);
            if (i > 0) {
                ctx.save();
                ctx.strokeStyle = T.divider;
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(b2.x + i * cw3, b2.y + 12);
                ctx.lineTo(b2.x + i * cw3, b2.y + b2.h - 12);
                ctx.stroke();
                ctx.restore();
            }
            text(ctx, c.label, x, b2.y + 30, { size: 16, weight: 500, color: T.sub, baseline: 'middle' });
            text(ctx, c.val, x - 1, b2.y + 90, { size: 44, weight: 500, color: c.color || T.title, baseline: 'middle', serif: true, maxWidth: cw3 - 36 });
            text(ctx, c.sub, x, b2.y + 138, { size: 14, color: T.muted, baseline: 'middle', maxWidth: cw3 - 36 });
        });

        drawFooter(ctx, T, W, H, meta, 1);
    }

    // ------------------------------------------------------------ 瑞士细线网格工具（N 列 M 行，无外盒子）
    function drawEditorialGrid(ctx, T, box, items, cols, opts = {}) {
        const rows = Math.ceil(items.length / cols);
        const gapY = opts.gapY || 0;
        const cellW = box.w / cols;
        const cellH = (box.h - gapY * (rows - 1)) / rows;
        // 横向与纵向细线
        for (let r = 1; r < rows; r++) {
            drawHairline(ctx, T, box.x, box.x + box.w, box.y + r * (cellH + gapY) - gapY / 2, T.divider, 1);
        }
        for (let c = 1; c < cols; c++) {
            ctx.save();
            ctx.strokeStyle = T.divider;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(Math.round(box.x + c * cellW) + 0.5, box.y + 14);
            ctx.lineTo(Math.round(box.x + c * cellW) + 0.5, box.y + box.h - 14);
            ctx.stroke();
            ctx.restore();
        }
        items.forEach((it, i) => {
            const col = i % cols, row = Math.floor(i / cols);
            const x = box.x + col * cellW + (col > 0 ? 28 : 4);
            const cw = cellW - 36;
            const cy = box.y + row * (cellH + gapY) + cellH / 2;
            text(ctx, it.label, x, cy - (opts.tight ? 42 : 50), { size: 17, weight: 500, color: T.sub, baseline: 'middle', maxWidth: cw });
            text(ctx, it.val, x - 1, cy + (opts.tight ? 6 : 6), { size: opts.valSize || 50, weight: 500, color: it.color || T.title, baseline: 'middle', serif: true, maxWidth: cw });
            if (it.sub) {
                wrapLinesSimple(ctx, it.sub, cw, opts.subSize || 14.5, 400).slice(0, 2).forEach((line, li) => {
                    text(ctx, line, x, cy + (opts.tight ? 46 : 56) + li * 23, { size: opts.subSize || 14.5, color: T.muted, baseline: 'middle', maxWidth: cw });
                });
            }
        });
    }

    function wrapLinesSimple(ctx, str, maxWidth, size, weight = 400) {
        ctx.save();
        setFont(ctx, size, weight, false);
        const out = [];
        let line = '';
        for (const ch of String(str || '')) {
            if (ch === '\n') { out.push(line); line = ''; continue; }
            if (line && ctx.measureText(line + ch).width > maxWidth) { out.push(line); line = ch; }
            else line += ch;
        }
        if (line) out.push(line);
        ctx.restore();
        return out.length ? out : [''];
    }

    function drawOverview(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 22);
        const bs = data.basic_stats || {};
        drawStandardHeader(ctx, T, W, 2, '数据总览', '数字里的这一年', `${meta.rangeLabel} · 私聊全算、群里我发全算、≤80人小群计入`);

        const privateMsg = Number(bs.private_messages || 0), groupMsg = Number(bs.group_messages || 0);
        const totalPG = Math.max(1, privateMsg + groupMsg);
        const pd = bs.platform_distribution || {};
        const wx = Number(pd.wechat || 0), qq = Number(pd.qq || 0), totalPlat = Math.max(1, wx + qq);
        const ml = data.deep_statistics?.message_length || {};
        const avgMsg = Math.round(Number(bs.avg_messages_per_active_day || 0));
        const pfCount = Number(bs.private_friends_count ?? bs.friends_count ?? 0);
        const gsCount = Number(bs.group_sessions_count || 0);

        const tiles = [
            { label: '我的发言字数', val: wanText(bs.sent_words ?? bs.total_words), sub: `收到 ${wanText(bs.received_words || 0)} 字 · 合计 ${wanText(bs.total_words)} 字`, color: T.accent },
            { label: '日均消息量', val: fmt(avgMsg), sub: '条 / 有消息的日子', color: T.accent2 },
            { label: '私聊好友数', val: fmt(pfCount), sub: '位一对一好友（不含群）', color: T.title },
            { label: '活跃群聊数', val: fmt(gsCount), sub: `个群会话 · 群消息占 ${(groupMsg / totalPG * 100).toFixed(1)}%`, color: T.palette[2] },
            { label: '我的平均句长', val: Number(ml.sent?.avg || (bs.sent_messages ? bs.sent_words / bs.sent_messages : bs.avg_words_per_message) || 0).toFixed(1), sub: `字 / 条 · 中位数 ${ml.sent?.median ?? '-'} 字`, color: T.palette[3] },
            { label: '私聊消息量', val: wanText(privateMsg), sub: `${fmt(privateMsg)} 条 · 双方合计`, color: T.palette[4] }
        ];

        const L = columnLayout(238, H - 124, [
            { key: 'grid', h: 430, flex: 1, maxH: 840 },
            { h: 34 },
            { key: 'plat', h: 236, maxH: 272 }
        ]);
        drawEditorialGrid(ctx, T, L.grid, tiles, 2, { valSize: 50, subSize: 14.5 });

        const pb = L.plat;
        fillBox(ctx, pb.x, pb.y, pb.w, pb.h, 6, T.card, T, false);
        text(ctx, '平台分工', pb.x + 30, pb.y + 38, { size: 21, weight: 600, color: T.title, baseline: 'middle', serif: true });
        text(ctx, `微信 ${(wx / totalPlat * 100).toFixed(1)}%  ·  QQ ${(qq / totalPlat * 100).toFixed(1)}%`, pb.x + pb.w - 30, pb.y + 38, { size: 15, weight: 500, color: T.accent, align: 'right', baseline: 'middle' });
        const barY = pb.y + 64, barW = pb.w - 60, sh = 22;
        const wxW = barW * (wx / totalPlat);
        ctx.save();
        ctx.fillStyle = T.track;
        ctx.fillRect(pb.x + 30, barY, barW, sh);
        if (wxW > 0) { ctx.fillStyle = T.accent2; ctx.fillRect(pb.x + 30, barY, wxW, sh); }
        if (wxW < barW) { ctx.fillStyle = T.accent; ctx.fillRect(pb.x + 30 + wxW, barY, barW - wxW, sh); }
        ctx.restore();
        text(ctx, `微信 ${wanText(wx)} 条`, pb.x + 30, barY + 38, { size: 14.5, color: T.muted, baseline: 'middle' });
        text(ctx, `QQ ${wanText(qq)} 条`, pb.x + pb.w - 30, barY + 38, { size: 14.5, color: T.muted, align: 'right', baseline: 'middle' });
        drawHairline(ctx, T, pb.x + 30, pb.x + pb.w - 30, pb.y + 140, T.cardBorder, 1);
        const pdetail = bs.platform_detail || {};
        const fmtLine = (d) => {
            if (!d) return '暂无明细';
            const wordsPart = d.sent_words != null ? `我发 ${wanText(d.sent_words)} 字` : `共 ${wanText(d.words)} 字`;
            return `发 ${fmt(d.sent)} · 收 ${fmt(d.received)} · ${wordsPart}`;
        };
        text(ctx, `微信    ${fmtLine(pdetail.wechat)}`, pb.x + 30, pb.y + 166, { size: 15.5, color: T.sub, baseline: 'middle' });
        text(ctx, `QQ     ${fmtLine(pdetail.qq)}`, pb.x + 30, pb.y + 202, { size: 15.5, color: T.sub, baseline: 'middle' });

        drawFooter(ctx, T, W, H, meta, 2);
    }

    function drawCalendarCard(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 33);
        const ta = data.time_analysis || {};
        const deep = data.deep_statistics || {};
        const dailyMap = {};
        (ta.daily_distribution || []).forEach(d => {
            const k = String(d?.date || '').slice(0, 10);
            const c = Number(d?.count || 0);
            if (k && c > 0) dailyMap[k] = c;
        });
        const activeDates = Object.keys(dailyMap).sort();
        let streak = Number(deep.activity?.longest_active_streak_days || 0);
        if (!streak && activeDates.length) {
            let prev = null, cur = 0;
            activeDates.forEach(ds => {
                const d = parseDate(ds);
                if (prev && Math.round((d - prev) / 86400000) === 1) cur += 1; else cur = 1;
                if (cur > streak) streak = cur;
                prev = d;
            });
        }

        drawStandardHeader(ctx, T, W, 3, '年度热力日历', `最长连续 ${fmt(streak)} 天`, `${meta.start.getMonth() + 1}月${meta.start.getDate()}日 至 ${meta.end.getMonth() + 1}月${meta.end.getDate()}日 · 共 ${fmt(activeDates.length)} 个活跃日`);

        const gridStart = new Date(meta.start.getFullYear(), meta.start.getMonth(), meta.start.getDate());
        gridStart.setDate(gridStart.getDate() - ((gridStart.getDay() + 6) % 7));
        const gridEnd = new Date(meta.end.getFullYear(), meta.end.getMonth(), meta.end.getDate());
        gridEnd.setDate(gridEnd.getDate() + (6 - ((gridEnd.getDay() + 6) % 7)));
        const weeks = Math.max(1, Math.round(((gridEnd - gridStart) / 86400000 + 1) / 7));

        const counts = Object.values(dailyMap).sort((a, b) => a - b);
        const q = p => counts[Math.min(counts.length - 1, Math.floor(counts.length * p))] || 1;
        const th = [q(0.25), q(0.5), q(0.75), q(0.9)];
        const levelFor = c => !c ? 0 : (c <= th[0] ? 1 : c <= th[1] ? 2 : c <= th[2] ? 3 : c <= th[3] ? 4 : 5);

        const padX = 28, gutterL = 30;
        const availW = (W - 128) - padX * 2 - gutterL;
        const gap = weeks >= 40 ? 4 : 6;
        const pitch = Math.max(10, Math.min(32, Math.floor(availW / weeks)));
        const cell = pitch - gap;
        const gridW = weeks * pitch - gap;
        const gridH = 7 * pitch - gap;
        const hmH = Math.round(gridH + 148);
        const gb = { x: 64, y: 236, w: W - 128, h: hmH };
        fillBox(ctx, gb.x, gb.y, gb.w, gb.h, 8, T.card, T, false);

        const startX = gb.x + padX + gutterL + Math.max(0, (availW - gridW) / 2);
        const startY = gb.y + 72;
        let lastMonth = '';
        for (let w = 0; w < weeks; w++) {
            let label = '';
            for (let d = 0; d < 7; d++) {
                const cur = new Date(gridStart.getTime() + (w * 7 + d) * 86400000);
                if (cur >= meta.start && cur <= meta.end) {
                    const mk = `${cur.getFullYear()}-${cur.getMonth()}`;
                    if (mk !== lastMonth) { label = `${cur.getMonth() + 1}月`; lastMonth = mk; }
                    break;
                }
            }
            if (label) text(ctx, label, startX + w * pitch, gb.y + 36, { size: 14, weight: 500, color: T.sub, baseline: 'middle' });
        }
        [['一', 0], ['三', 2], ['五', 4], ['日', 6]].forEach(([lbl, row]) => {
            text(ctx, lbl, startX - 10, startY + row * pitch + cell / 2, { size: 13, color: T.muted, align: 'right', baseline: 'middle' });
        });
        for (let w = 0; w < weeks; w++) {
            for (let r = 0; r < 7; r++) {
                const cur = new Date(gridStart.getTime() + (w * 7 + r) * 86400000);
                if (cur < meta.start || cur > meta.end) continue;
                const cx = startX + w * pitch, cy = startY + r * pitch;
                const c = dailyMap[isoKey(cur)] || 0;
                fillBox(ctx, cx, cy, cell, cell, 2, T.heat[levelFor(c)], null, false);
            }
        }
        drawHairline(ctx, T, gb.x + 28, gb.x + gb.w - 28, gb.y + gb.h - 64, T.cardBorder, 1);
        const legendY = gb.y + gb.h - 32;
        text(ctx, '色深按全年每日条数四分位划分', gb.x + 28, legendY, { size: 13.5, color: T.muted, baseline: 'middle' });
        text(ctx, '少', gb.x + gb.w - 236, legendY, { size: 13.5, color: T.muted, align: 'right', baseline: 'middle' });
        for (let i = 0; i < 6; i++) {
            fillBox(ctx, gb.x + gb.w - 220 + i * 26, legendY - 8, 18, 16, 2, T.heat[i], null, false);
        }
        text(ctx, '多', gb.x + gb.w - 56, legendY, { size: 13.5, color: T.muted, baseline: 'middle' });

        const summary = ta.summary || {};
        const busyDateStr = summary.busiest_day?.date || activeDates.slice().sort((a, b) => dailyMap[b] - dailyMap[a])[0] || meta.endStr;
        const busyDate = parseDate(busyDateStr);
        const busyCount = dailyMap[busyDateStr] || summary.busiest_day?.count || 0;
        const totalCount = Number(data.basic_stats?.total_messages || 1);
        const share = (busyCount / totalCount * 100).toFixed(1);
        const wdTotals = [0, 0, 0, 0, 0, 0, 0];
        activeDates.forEach(k => {
            const d = parseDate(k);
            wdTotals[(d.getDay() + 6) % 7] += dailyMap[k];
        });
        const wdNames = ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'];
        let bestWd = 0;
        wdTotals.forEach((v, i) => { if (v > wdTotals[bestWd]) bestWd = i; });
        const bmStr = summary.busiest_month?.month || '';
        const bmLabel = bmStr ? `${Number(bmStr.slice(5, 7)) || 1}月` : '-';
        const bmCount = Number(summary.busiest_month?.count || 0) || (ta.monthly_distribution || []).reduce((m, x) => Math.max(m, Number(x.count || 0)), 0);
        const coverPct = meta.rangeDays ? (activeDates.length / meta.rangeDays * 100).toFixed(1) : '0.0';

        const cards = [
            { label: '消息最多的一天', val: busyDate ? `${busyDate.getMonth() + 1}月${busyDate.getDate()}日` : busyDateStr, sub: `${fmt(busyCount)} 条 · 占全期 ${share}%`, color: T.accent },
            { label: '最活跃的星期', val: wdNames[bestWd], sub: `累计 ${fmt(wdTotals[bestWd])} 条消息`, color: T.accent2 },
            { label: '最热闹的月份', val: bmLabel, sub: `${fmt(bmCount)} 条消息`, color: T.palette[2] },
            { label: '活跃天数覆盖', val: `${coverPct}%`, sub: `共 ${fmt(activeDates.length)} 天有消息`, color: T.palette[3] }
        ];
        const gridBox = { x: 64, y: gb.y + gb.h + 28, w: W - 128, h: (H - 124) - (gb.y + gb.h + 28) };
        drawEditorialGrid(ctx, T, gridBox, cards, 2, { tight: true, valSize: 38, subSize: 15 });

        drawFooter(ctx, T, W, H, meta, 3);
    }

    function drawFriends(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 44);
        const social = data.social_analysis || {};
        const limit = meta.fullMode ? Math.min(meta.rankLimit || 20, 20) : 10;
        const rankings = (social.rankings || []).slice(0, limit);
        const sub = meta.fullMode
            ? `私聊互动 Top ${Math.min(rankings.length, limit)}（双栏呈现）· 共 ${fmt(social.total_friends || 0)} 位私聊联系人`
            : `私聊互动最多的 ${Math.min(10, rankings.length)} 位朋友 · 含双方发送构成`;
        drawStandardHeader(ctx, T, W, 4, '好友排行榜', '我的年度聊天搭子', sub);

        const topY = 236, botY = H - 124;
        if (!rankings.length) {
            drawHairline(ctx, T, 64, W - 64, topY, T.divider, 1);
            text(ctx, '暂无排行数据', W / 2, (topY + botY) / 2, { size: 24, color: T.muted, align: 'center', baseline: 'middle', serif: true });
            drawFooter(ctx, T, W, H, meta, 4);
            return;
        }
        const maxCount = Math.max(...rankings.map(r => Number(r.message_count || 0)), 1);

        if (meta.fullMode) {
            const perCol = Math.ceil(rankings.length / 2);
            const colW = (W - 128 - 40) / 2;
            const pitch = (botY - topY) / perCol;
            rankings.forEach((r, i) => {
                const col = Math.floor(i / perCol), row = i % perCol;
                const x = 64 + col * (colW + 40), ry = topY + row * pitch;
                drawHairline(ctx, T, x, x + colW, ry + pitch, T.cardBorder, 1);
                const cy = ry + pitch / 2;
                text(ctx, String(i + 1).padStart(2, '0'), x + 20, cy, { size: 22, weight: 500, color: i < 3 ? T.accent : T.muted, align: 'center', baseline: 'middle', serif: true });
                const p = formatter(r.friend_name, r.avatar, r.user_id);
                drawAvatarCircle(ctx, p, x + 56, cy, Math.min(21, pitch * 0.28), images, T);
                text(ctx, p.name, x + 86, cy - 11, { size: 20, weight: 600, color: T.title, baseline: 'middle', maxWidth: colW - 250 });
                text(ctx, `发 ${wanText(r.sent_count || 0)} · 收 ${wanText(r.received_count || 0)}`, x + 86, cy + 15, { size: 13, color: T.muted, baseline: 'middle', maxWidth: colW - 250 });
                text(ctx, fmt(r.message_count), x + colW, cy - 2, { size: 22, weight: 500, color: T.title, align: 'right', baseline: 'middle', serif: true });
                progressBar(ctx, x + colW - 100, cy + 16, 100, 4, Number(r.message_count || 0) / maxCount, i < 3 ? T.accentStrong : hexAlpha(T.accentStrong, 0.65), T.track);
            });
            drawHairline(ctx, T, 64, 64 + colW, topY, T.divider, 1);
            drawHairline(ctx, T, 64 + colW + 40, W - 64, topY, T.divider, 1);
        } else {
            const n = rankings.length;
            const pitch = (botY - topY) / n;
            drawHairline(ctx, T, 64, W - 64, topY, T.divider, 1.5);
            rankings.forEach((r, i) => {
                const ry = topY + i * pitch, cy = ry + pitch / 2;
                const isTop = i < 3;
                drawHairline(ctx, T, 64, W - 64, ry + pitch, i === n - 1 ? T.divider : T.cardBorder, 1);
                text(ctx, String(i + 1).padStart(2, '0'), 64 + 24, cy, { size: 25, weight: 500, color: isTop ? T.accent : T.muted, align: 'center', baseline: 'middle', serif: true });
                const p = formatter(r.friend_name, r.avatar, r.user_id);
                drawAvatarCircle(ctx, p, 64 + 78, cy, Math.min(23, pitch * 0.31), images, T);
                const nameX = 64 + 114;
                text(ctx, p.name, nameX, cy - 12, { size: 23, weight: 600, color: T.title, baseline: 'middle', maxWidth: 250 });
                const subTxt = (r.sent_count != null && r.received_count != null)
                    ? `我发 ${wanText(r.sent_count)} · 对方发 ${wanText(r.received_count)}`
                    : `占 Top${n} 合计 ${(Number(r.message_count || 0) / (rankings.reduce((s, x) => s + Number(x.message_count || 0), 0) || 1) * 100).toFixed(1)}%`;
                text(ctx, subTxt, nameX, cy + 16, { size: 14, color: T.muted, baseline: 'middle', maxWidth: 270 });
                const barStart = 64 + 400, barEnd = W - 64 - 218;
                progressBar(ctx, barStart, cy - 4, Math.max(60, barEnd - barStart), 8, Number(r.message_count || 0) / maxCount, isTop ? T.accentStrong : hexAlpha(T.accentStrong, 0.68), T.track);
                text(ctx, `${fmt(r.message_count)}`, W - 64 - 34, cy - 4, { size: 24, weight: 500, color: isTop ? T.accent : T.title, align: 'right', baseline: 'middle', serif: true });
                text(ctx, '条', W - 64, cy - 2, { size: 14, color: T.muted, align: 'right', baseline: 'middle' });
            });
        }
        drawFooter(ctx, T, W, H, meta, 4);
    }

    function drawRhythm24(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 55);
        const ta = data.time_analysis || {};
        const hourly = Array.from({ length: 24 }, (_, h) => {
            const item = (ta.hourly_distribution || []).find(x => Number(x.hour) === h);
            return item ? Number(item.count || 0) : 0;
        });
        const totalH = hourly.reduce((s, v) => s + v, 0) || 1;
        const night = hourly.slice(0, 6).reduce((s, v) => s + v, 0);
        const nightPct = (night / totalH * 100).toFixed(1);
        let peakH = 0;
        hourly.forEach((v, i) => { if (v > hourly[peakH]) peakH = i; });
        let quietH = 0;
        hourly.forEach((v, i) => { if (v < hourly[quietH]) quietH = i; });
        const nightTitle = Number(nightPct) >= 15 ? '夜深了，对话框还亮着' : (peakH >= 20 || peakH <= 1 ? '夜晚是属于聊天的时刻' : '我的 24 小时聊天生物钟');
        drawStandardHeader(ctx, T, W, 5, '作息曲线', nightTitle, '计入口径内消息按本地小时分布（0–23 时）');

        const L = columnLayout(236, H - 124, [
            { key: 'chart', h: 490, flex: 1, maxH: 960 },
            { h: 32 },
            { key: 'stats', h: 172, maxH: 220 }
        ]);

        const cb = L.chart;
        fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 8, T.card, T, false);
        const padL = 58, padR = 28, padT = 58, padB = 56;
        const pw = cb.w - padL - padR;
        const bandW = pw * (6 / 24);
        ctx.save();
        ctx.fillStyle = hexAlpha(T.accent2, 0.06);
        ctx.fillRect(cb.x + padL, cb.y + padT, bandW, cb.h - padT - padB);
        ctx.restore();
        text(ctx, '深夜 00–06 时', cb.x + padL + 12, cb.y + padT + 18, { size: 13, weight: 500, color: T.muted, baseline: 'middle', tracking: 1 });

        const { pts, box } = drawLineArea(ctx, hourly, { x: cb.x, y: cb.y, w: cb.w, h: cb.h }, T.accentStrong, T, { padL, padR, padT, padB });
        for (let h = 0; h < 24; h += 3) {
            const x = box.x + box.w * (h / 23);
            text(ctx, `${String(h).padStart(2, '0')}:00`, x, cb.y + cb.h - 26, { size: 13.5, color: T.muted, align: 'center', baseline: 'middle', numeric: true });
        }
        const pk = pts[peakH];
        if (pk) {
            ctx.save();
            ctx.beginPath();
            ctx.arc(pk.x, pk.y, 5.5, 0, Math.PI * 2);
            ctx.fillStyle = T.accent;
            ctx.fill();
            ctx.lineWidth = 2.5;
            ctx.strokeStyle = T.card;
            ctx.stroke();
            ctx.restore();
            const lbl = `${String(peakH).padStart(2, '0')}:00 高峰 · ${wanText(hourly[peakH])} 条`;
            const bw = textWidth(ctx, lbl, 15, 500) + 32;
            const bx = Math.min(cb.x + cb.w - bw - 20, Math.max(cb.x + 20, pk.x - bw / 2));
            const by = Math.max(cb.y + 18, pk.y - 64);
            fillBox(ctx, bx, by, bw, 38, 4, T.title, null, false);
            text(ctx, lbl, bx + bw / 2, by + 19, { size: 15, weight: 500, color: T.card, align: 'center', baseline: 'middle' });
        }

        const stats = [
            { label: '深夜消息占比（0–6 点）', val: `${nightPct}%`, sub: `${wanText(night)} 条深夜消息`, color: T.accent },
            { label: '一天中的最高峰', val: `${String(peakH).padStart(2, '0')}:00`, sub: `${fmt(hourly[peakH])} 条消息` },
            { label: '最安静的时段', val: `${String(quietH).padStart(2, '0')}:00`, sub: `仅 ${fmt(hourly[quietH])} 条消息` }
        ];
        const sb = L.stats;
        drawHairline(ctx, T, sb.x, sb.x + sb.w, sb.y, T.divider, 1);
        const cw3 = sb.w / 3;
        stats.forEach((s, i) => {
            const x = sb.x + i * cw3 + (i > 0 ? 28 : 4);
            if (i > 0) {
                ctx.save();
                ctx.strokeStyle = T.divider;
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(sb.x + i * cw3, sb.y + 16);
                ctx.lineTo(sb.x + i * cw3, sb.y + sb.h - 16);
                ctx.stroke();
                ctx.restore();
            }
            text(ctx, s.label, x, sb.y + 34, { size: 15.5, color: T.sub, baseline: 'middle', maxWidth: cw3 - 36 });
            text(ctx, s.val, x - 1, sb.y + 92, { size: 46, weight: 500, color: s.color || T.title, baseline: 'middle', serif: true });
            text(ctx, s.sub, x, sb.y + 138, { size: 14, color: T.muted, baseline: 'middle' });
        });

        drawFooter(ctx, T, W, H, meta, 5);
    }

    function drawSeasons(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 66);
        const ta = data.time_analysis || {};
        const monthly = ta.monthly_distribution || [];
        drawStandardHeader(ctx, T, W, 6, '时间节奏', '哪个月份最热闹？', '计入口径内消息按自然月与星期汇总 · 柱上数字为条数');

        const L = columnLayout(236, H - 124, [
            { key: 'months', h: 420, flex: 3, maxH: 700 },
            { h: 24 },
            { key: 'weekdays', h: 270, flex: 2, maxH: 460 }
        ]);

        const mb = L.months;
        fillBox(ctx, mb.x, mb.y, mb.w, mb.h, 8, T.card, T, false);
        let maxIdx = 0;
        monthly.forEach((m, i) => { if (Number(m.count) > Number(monthly[maxIdx]?.count || 0)) maxIdx = i; });
        text(ctx, '逐月消息走势', mb.x + 30, mb.y + 40, { size: 22, weight: 600, color: T.title, baseline: 'middle', serif: true });
        if (monthly[maxIdx]) {
            text(ctx, `峰值 ${Number(monthly[maxIdx].month?.slice(5)) || (maxIdx + 1)} 月 · ${fmt(monthly[maxIdx].count)} 条`, mb.x + mb.w - 30, mb.y + 40, { size: 15, weight: 500, color: T.accent, align: 'right', baseline: 'middle' });
        }
        const mLabels = monthly.map(m => `${Number(String(m.month || '').slice(5, 7)) || 0}月`);
        drawBarsVertical(ctx, mLabels, monthly.map(m => Number(m.count || 0)), { x: mb.x + 16, y: mb.y + 62, w: mb.w - 32, h: mb.h - 78 }, T, { highlightIdx: maxIdx, showValues: true, valueSize: monthly.length > 14 ? 12.5 : 14, labelSize: 14 });

        const wb = L.weekdays;
        fillBox(ctx, wb.x, wb.y, wb.w, wb.h, 8, T.card, T, false);
        const wdLabels = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
        const wdCounts = wdLabels.map((lbl, i) => {
            const found = (ta.weekday_distribution || []).find(x => x.weekday === lbl);
            if (found) return Number(found.count || 0);
            let sum = 0;
            (ta.daily_distribution || []).forEach(d => {
                const dt = parseDate(d.date);
                if (dt && (dt.getDay() + 6) % 7 === i) sum += Number(d.count || 0);
            });
            return sum;
        });
        let bestW = 0;
        wdCounts.forEach((v, i) => { if (v > wdCounts[bestW]) bestW = i; });
        text(ctx, '星期规律', wb.x + 30, wb.y + 40, { size: 22, weight: 600, color: T.title, baseline: 'middle', serif: true });
        text(ctx, `最活跃：星期${'一二三四五六日'[bestW]}`, wb.x + wb.w - 30, wb.y + 40, { size: 15, weight: 500, color: T.accent2, align: 'right', baseline: 'middle' });
        drawBarsVertical(ctx, wdLabels, wdCounts, { x: wb.x + 16, y: wb.y + 58, w: wb.w - 32, h: wb.h - 70 }, T, { highlightIdx: bestW, showValues: true, highlightColor: T.accent2, maxBar: 46, labelSize: 14.5 });

        drawFooter(ctx, T, W, H, meta, 6);
    }

    function drawStyle(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 77);
        const bs = data.basic_stats || {};
        const ml = data.deep_statistics?.message_length || {};
        drawStandardHeader(ctx, T, W, 7, '聊天风格', '我都是这样聊天的', '句长仅计文本与引用回复字符（含标点）· 成分按全部计入类型统计');

        const breakdown = buildTypeBreakdown(bs.type_distribution, 10);
        const barsData = breakdown.items.map(([label, value], i) => ({ label, value, color: typeColor(i, label) }));
        const shownTotal = breakdown.total;

        const L = columnLayout(236, H - 124, [
            { key: 'lengths', h: 204 },
            { h: 26 },
            { key: 'types', h: 480, flex: 1 }
        ]);

        const lb = L.lengths;
        fillBox(ctx, lb.x, lb.y, lb.w, lb.h, 8, T.card, T, false);
        const halfW = lb.w / 2;
        const sAvg = Number(ml.sent?.avg || (bs.sent_messages ? bs.sent_words / bs.sent_messages : 0) || 0);
        const rAvg = Number(ml.received?.avg || (bs.received_messages ? bs.received_words / bs.received_messages : 0) || 0);
        const mMax = Math.max(sAvg, rAvg, 1);
        const lenItems = [
            { title: '我的平均句长', val: sAvg.toFixed(1), extra: ml.sent ? `中位数 ${ml.sent.median} 字 · 最长 ${ml.sent.max} 字` : `累计发出 ${wanText(bs.sent_words)} 字`, color: T.accent },
            { title: '他人平均句长（私聊+小群）', val: rAvg.toFixed(1), extra: ml.received ? `中位数 ${ml.received.median} 字 · 最长 ${ml.received.max} 字` : `累计收到 ${wanText(bs.received_words)} 字`, color: T.accent2 }
        ];
        lenItems.forEach((it, i) => {
            const x = lb.x + i * halfW + (i > 0 ? 32 : 28);
            if (i > 0) {
                ctx.save();
                ctx.strokeStyle = T.divider;
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(lb.x + i * halfW, lb.y + 24);
                ctx.lineTo(lb.x + i * halfW, lb.y + lb.h - 24);
                ctx.stroke();
                ctx.restore();
            }
            text(ctx, it.title, x, lb.y + 38, { size: 17, weight: 500, color: T.sub, baseline: 'middle', maxWidth: halfW - 52 });
            text(ctx, it.val, x - 1, lb.y + 102, { size: 50, weight: 500, color: it.color, baseline: 'middle', serif: true });
            const uw = textWidth(ctx, it.val, 50, 500, false, true);
            text(ctx, '字', x + uw + 8, lb.y + 102, { size: 19, weight: 500, color: T.sub, baseline: 'middle' });
            progressBar(ctx, x, lb.y + 140, halfW - 60, 6, Number(it.val) / mMax, it.color, T.track);
            text(ctx, it.extra, x, lb.y + 174, { size: 14, color: T.muted, baseline: 'middle', maxWidth: halfW - 56 });
        });

        const tb = L.types;
        fillBox(ctx, tb.x, tb.y, tb.w, tb.h, 8, T.card, T, false);
        text(ctx, '消息成分构成', tb.x + 28, tb.y + 38, { size: 22, weight: 600, color: T.title, baseline: 'middle', serif: true });
        text(ctx, `共 ${fmt(barsData.reduce((s, b) => s + b.value, 0))} 条计入消息`, tb.x + tb.w - 28, tb.y + 38, { size: 14.5, color: T.muted, align: 'right', baseline: 'middle' });

        const sx = tb.x + 28, sw = tb.w - 56, sy = tb.y + 64, sh = 20;
        let curX = sx;
        barsData.forEach((b, i) => {
            const segW = sw * (b.value / shownTotal);
            if (segW <= 0.2) return;
            const drawW = Math.max(0.5, segW - (segW > 5 ? 2 : 0));
            ctx.save();
            ctx.fillStyle = b.color;
            ctx.fillRect(curX, sy, drawW, sh);
            ctx.restore();
            curX += segW;
        });

        const listTop = sy + sh + 22;
        const listBottom = tb.y + tb.h - 20;
        const rowH = Math.min(62, (listBottom - listTop) / barsData.length);
        const blockH = rowH * barsData.length;
        const startY = listTop + Math.max(0, (listBottom - listTop - blockH) / 2);
        const maxTypeVal = Math.max(...barsData.map(b => b.value), 1);
        barsData.forEach((b, i) => {
            const ry = startY + i * rowH;
            const cy = ry + rowH / 2;
            if (i > 0) drawHairline(ctx, T, tb.x + 28, tb.x + tb.w - 28, ry, T.cardBorder, 1);
            fillBox(ctx, tb.x + 28, cy - 6, 12, 12, 2, b.color, null, false);
            text(ctx, b.label, tb.x + 52, cy, { size: 18.5, weight: 500, color: T.title, baseline: 'middle', maxWidth: 150 });
            const right = tb.x + tb.w - 28;
            const barEnd = right - 218, barStart = tb.x + 204;
            if (barEnd > barStart + 20) {
                progressBar(ctx, barStart, cy - 4, barEnd - barStart, 8, b.value / maxTypeVal, b.color, T.track);
            }
            text(ctx, fmt(b.value), right - 108, cy, { size: 15, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
            text(ctx, `${(b.value / shownTotal * 100).toFixed(1)}%`, right, cy, { size: 19, weight: 500, color: T.title, align: 'right', baseline: 'middle', serif: true });
        });

        drawFooter(ctx, T, W, H, meta, 7);
    }

    function drawWords(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 88);
        const vocab = data.deep_statistics?.vocabulary || {};
        drawStandardHeader(ctx, T, W, 8, '年度词云', '那些反复出现的话', '上方为计入消息高频词 · 下方左列仅我发，右列含私聊对方与小群');

        const hasAll = (vocab.all_keywords || []).length > 0;
        const L = columnLayout(236, H - 124, [
            { key: 'cloud', h: 420, flex: 1, maxH: 960 },
            { h: 24 },
            { key: 'phrases', h: 292, maxH: 320 }
        ]);

        const cb = L.cloud;
        fillBox(ctx, cb.x, cb.y, cb.w, cb.h, 8, T.bg[0], T, false);
        if (hasAll) {
            layoutWordCloud(ctx, vocab.all_keywords || [], { x: cb.x + 28, y: cb.y + 24, w: cb.w - 56, h: cb.h - 48 }, T);
        } else {
            text(ctx, '这份报告未包含词频统计数据', W / 2, cb.y + cb.h / 2 - 26, { size: 26, weight: 600, color: T.title, align: 'center', baseline: 'middle', serif: true });
            text(ctx, '重新生成个人报告并开启深度分析即可解锁词云与口头禅', W / 2, cb.y + cb.h / 2 + 26, { size: 17, color: T.muted, align: 'center', baseline: 'middle', maxWidth: cb.w - 80 });
        }

        const pb = L.phrases;
        fillBox(ctx, pb.x, pb.y, pb.w, pb.h, 8, T.card, T, false);
        const colW = (pb.w - 96) / 2;
        const stopWords = /^(微信|qq|图片|链接|文件|视频|语音|表情|红包|消息)$/i;
        const clean = arr => (arr || []).filter(k => {
            const w = String(k.word || '').trim();
            return w.length >= 1 && w.length <= 8 && !stopWords.test(w);
        }).sort((a, b) => Number(b.frequency ?? b.count ?? b.weight ?? 0) - Number(a.frequency ?? a.count ?? a.weight ?? 0)).slice(0, 5);
        const colsData = [
            { title: '我的高频口头禅', rows: clean(vocab.sent_keywords), color: T.accent },
            { title: '他人高频词（含小群）', rows: clean(vocab.received_keywords), color: T.accent2 }
        ];
        ctx.save();
        ctx.strokeStyle = T.divider;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(pb.x + pb.w / 2, pb.y + 24);
        ctx.lineTo(pb.x + pb.w / 2, pb.y + pb.h - 24);
        ctx.stroke();
        ctx.restore();
        colsData.forEach((col, ci) => {
            const x = pb.x + 28 + ci * (colW + 40);
            text(ctx, col.title, x, pb.y + 36, { size: 19, weight: 600, color: T.title, baseline: 'middle', serif: true });
            if (!col.rows.length) {
                text(ctx, '暂无数据', x, pb.y + 120, { size: 17, color: T.muted, baseline: 'middle' });
                return;
            }
            col.rows.forEach((k, i) => {
                const ry = pb.y + 78 + i * 41;
                if (i > 0) drawHairline(ctx, T, x, x + colW, ry - 20.5, T.cardBorder, 1);
                text(ctx, String(i + 1).padStart(2, '0'), x + 2, ry, { size: 15, color: T.muted, baseline: 'middle', serif: true });
                text(ctx, String(k.word), x + 36, ry, { size: 19, weight: 500, color: i < 2 ? col.color : T.text, baseline: 'middle', maxWidth: colW - 120 });
                text(ctx, `${fmt(k.frequency ?? k.count ?? k.weight)} 次`, x + colW, ry, { size: 14.5, color: T.muted, align: 'right', baseline: 'middle', numeric: true });
            });
        });

        drawFooter(ctx, T, W, H, meta, 8);
    }

    function drawMoments(ctx, T, meta, data, formatter, images, H) {
        const W = 1080;
        drawBackground(ctx, T, W, H, 99);
        drawStandardHeader(ctx, T, W, 9, '高光时刻', '这一年最闪光的时刻', '有些数字会过去，但当时的快乐是真的');

        const ta = data.time_analysis || {};
        const deep = data.deep_statistics || {};
        const summary = ta.summary || {};
        const topFriend = (data.social_analysis?.rankings || [])[0];
        const bd = summary.busiest_day || {};
        const bdDate = parseDate(bd.date);
        const bdLabel = bdDate ? `${bdDate.getMonth() + 1}月${bdDate.getDate()}日` : (bd.date || '-');
        const burst = (deep.conversation?.burst_rankings || [])[0];
        const friendReply = deep.reply_time?.friend_reply?.overall || {};
        const myReply = deep.reply_time?.my_reply?.overall || {};
        const kwAll = (deep.vocabulary?.all_keywords || []).slice().sort((a, b) => Number(b.frequency ?? b.count ?? b.weight) - Number(a.frequency ?? a.count ?? a.weight));
        const topWord = kwAll.find(k => String(k.word || '').length >= 2) || kwAll[0];

        const candidates = [
            {
                big: fmt(bd.count || (ta.daily_distribution || []).reduce((m, x) => Math.max(m, Number(x.count || 0)), 0)), unit: '条',
                title: bd.date ? `单日最高消息量 · ${bdLabel}` : '单日最高消息量',
                sub: '这一天的话，比平常任何一天都多'
            },
            burst && Number(burst.max_continuous_messages || 0) > 0 ? {
                big: fmt(burst.max_continuous_messages), unit: '连',
                title: `最长连续互动 · 和 ${formatter(burst.friend_name, burst.avatar, burst.user_id).name}`,
                sub: '你一言我一语，停不下来的一串对话'
            } : {
                big: `${wanText(data.basic_stats?.private_messages || 0)}`, unit: '条',
                title: '一对一私聊累计消息',
                sub: topFriend ? `其中和 ${formatter(topFriend.friend_name, topFriend.avatar, topFriend.user_id).name} 聊得最多` : '真心话都藏在私聊里'
            },
            (friendReply.median_text || Number(friendReply.median_seconds || 0) > 0) ? {
                big: friendReply.median_text || `${Math.round(friendReply.median_seconds || 0)}秒`, unit: '',
                title: '对方回复我的中位速度',
                sub: `我回复对方的中位速度是 ${myReply.median_text || '-'}`
            } : {
                big: fmt(data.basic_stats?.active_days || meta.rangeDays), unit: '天',
                title: '有消息往来的日子',
                sub: `报告期共 ${fmt(meta.rangeDays)} 天，日常点滴都有记录`
            },
            topWord ? {
                big: `「${topWord.word}」`, unit: '',
                title: `年度口头禅 · 出现 ${fmt(topWord?.frequency ?? topWord?.count ?? 0)} 次`,
                sub: topFriend ? `最常聊的人是 ${formatter(topFriend.friend_name, topFriend.avatar, topFriend.user_id).name}` : '每一次开口都有迹可循'
            } : {
                big: wanText(data.basic_stats?.sent_words ?? data.basic_stats?.total_words ?? 0), unit: '字',
                title: '我发出的文字总量',
                sub: topFriend ? `最常聊的人：${formatter(topFriend.friend_name, topFriend.avatar, topFriend.user_id).name}` : '一字一句都是生活的注脚'
            }
        ];
        const records = candidates.slice(0, 4);
        const L = columnLayout(236, H - 124, [
            { key: 'records', h: 490, flex: 1 },
            { h: 28 },
            { key: 'quote', h: 172, maxH: 220 }
        ]);

        const rb = L.records;
        drawHairline(ctx, T, rb.x, rb.x + rb.w, rb.y, T.divider, 1);
        const rh = rb.h / records.length;
        records.forEach((r, i) => {
            const y = rb.y + i * rh;
            const cy = y + rh / 2;
            drawHairline(ctx, T, rb.x, rb.x + rb.w, y + rh, T.divider, 1);
            text(ctx, String(i + 1).padStart(2, '0'), rb.x + 2, cy, { size: 18, color: T.muted, baseline: 'middle', serif: true });
            const bigStr = String(r.big);
            const bigSize = bigStr.length > 10 ? 34 : (bigStr.length > 7 ? 40 : 48);
            const leftX = rb.x + 44;
            text(ctx, bigStr, leftX, cy, { size: bigSize, weight: 500, color: i === 0 ? T.accent : T.title, baseline: 'middle', maxWidth: 292, serif: true });
            if (r.unit) {
                const bw = Math.min(textWidth(ctx, bigStr, bigSize, 500, false, true), 292);
                text(ctx, r.unit, leftX + bw + 8, cy + 2, { size: 18, weight: 500, color: T.sub, baseline: 'middle' });
            }
            const tx = rb.x + 370;
            const tw = rb.w - 370;
            text(ctx, r.title, tx, cy - 19, { size: 22, weight: 600, color: T.title, baseline: 'middle', serif: true, maxWidth: tw });
            text(ctx, r.sub, tx, cy + 21, { size: 16.5, color: T.sub, baseline: 'middle', maxWidth: tw });
        });

        const qb = L.quote;
        fillBox(ctx, qb.x, qb.y, qb.w, qb.h, 8, T.soft, null, false);
        ctx.save();
        ctx.fillStyle = T.accent;
        ctx.fillRect(qb.x, qb.y + 24, 3, qb.h - 48);
        ctx.restore();
        const midQ = qb.y + qb.h / 2;
        text(ctx, `“一年 ${fmt(data.basic_stats?.active_days || 0)} 天有消息的日子，`, W / 2 + 8, midQ - 25, { size: 27, weight: 600, color: T.title, align: 'center', baseline: 'middle', serif: true, maxWidth: qb.w - 60 });
        text(ctx, '都是把普通日子聊成故事的证据。”', W / 2 + 8, midQ + 27, { size: 27, weight: 600, color: T.accent, align: 'center', baseline: 'middle', serif: true, maxWidth: qb.w - 60 });

        drawFooter(ctx, T, W, H, meta, 9);
    }

    // ------------------------------------------------------------ 渲染全部卡片
    const CARD_RENDERERS = {
        cover: drawCover, overview: drawOverview, calendar: drawCalendarCard, friends: drawFriends,
        rhythm24: drawRhythm24, seasons: drawSeasons, style: drawStyle, words: drawWords, moments: drawMoments
    };

    let extApi = null;
    const EXT_TOOLKIT = {
        fmt, wanText, shortAxis, escapeHtml, parseDate, isoKey, mulberry32, fontStr, setFont, fitText,
        rr, fillBox, text, textWidth, pill, progressBar, columnLayout, drawBackground, drawFooter,
        drawStandardHeader, drawAvatarCircle, drawLineArea, drawBarsVertical, layoutWordCloud,
        buildMeta, normalizeTypes, buildTypeBreakdown, buildPieEntries, typeColor, TYPE_PALETTE, stripEmoji, drawHairline,
        hexAlpha, FONT_TEXT, FONT_NUM, FONT_SERIF
    };

    function getExt() {
        if (!extApi && window.ReportExportExt && typeof window.ReportExportExt.create === 'function') {
            try { extApi = window.ReportExportExt.create(EXT_TOOLKIT); }
            catch (err) { console.error('[ReportExport] 扩展卡片模块初始化失败', err); }
        }
        return extApi;
    }

    let groupExtApi = null;
    function getGroupExt() {
        if (!groupExtApi && window.ReportGroupExport && typeof window.ReportGroupExport.create === 'function') {
            try {
                groupExtApi = window.ReportGroupExport.create(Object.assign({}, EXT_TOOLKIT, {
                    loadImageMap, encodeCanvasFast, canvasToBlob, saveBlob, THEMES
                }));
            } catch (err) {
                console.error('[ReportExport] 群聊年报导出模块初始化失败', err);
            }
        }
        return groupExtApi;
    }

    function getCatalog(reportData, mode = 'nine') {
        if (isGroupReportData(reportData)) {
            const ge = getGroupExt();
            if (ge && typeof ge.buildCatalog === 'function') return ge.buildCatalog(reportData, mode);
        }
        const ext = getExt();
        if (ext && typeof ext.buildCatalog === 'function') return ext.buildCatalog(reportData, mode, CARD_DEFS);
        return CARD_DEFS.map(d => ({ id: d.id, kind: 'base', baseKey: d.id, name: d.name, fileSlug: d.file.replace(/\.png$/i, ''), isCore: true }));
    }

    function slugFilePart(str) {
        return String(str || '卡片').replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 48) || '卡片';
    }

    async function renderCards(reportData, options = {}) {
        const T = THEMES[options.theme] || THEMES.lavender;
        const catalog = getCatalog(reportData, options.catalogMode || 'nine');
        const meta = buildMeta(reportData, options);
        const W = 1080;
        const H = options.ratio === '3:4' ? 1440 : 1080;
        const scale = Number(options.scale || 1);
        const directory = await loadUserDirectory();
        const formatter = createPersonFormatter(meta.privacy, meta, reportData, directory);
        const urls = collectAvatarUrls(reportData, formatter);
        // 双人报告对方头像补充进预加载列表
        const u2 = reportData.participants?.user2;
        if (u2 && meta.privacy === 'real') {
            const u2av = u2.avatar_url || (u2.id ? `/api/users/${encodeURIComponent(u2.id)}/avatar` : '');
            if (u2av && !urls.includes(u2av)) urls.push(u2av);
        }
        if (isGroupReportData(reportData) && meta.privacy !== 'mask') {
            const ge = getGroupExt();
            const groupUrls = meta.privacy === 'real' && ge?.collectPosterUrls
                ? ge.collectPosterUrls(reportData, meta)
                : [];
            groupUrls.forEach(u => { if (!urls.includes(u)) urls.push(u); });
            if (meta.privacy !== 'real') urls.length = 0;
        }
        const images = await loadImageMap(urls, options.avatarTimeout || (isGroupReportData(reportData) ? 6000 : 4500));

        const ext = getExt();
        const groupExt = getGroupExt();
        const only = Array.isArray(options.only) ? new Set(options.only) : null;
        const targets = catalog.map((def, i) => ({ def, catalogIndex: i })).filter(x => !only || only.has(x.def.id));
        const results = new Array(targets.length);
        const extName = options.format === 'jpg' ? 'jpg' : 'png';
        const prevPage = { ...currentRenderPage };
        const prevScopeText = currentRenderScope.text;
        const concurrency = Math.max(1, Math.min(16, Number(options.concurrency) || EXPORT_CONCURRENCY));
        let nextIdx = 0;
        let doneCount = 0;
        const pendingCallbacks = new Set();

        // 单卡绘制过程完全同步（内部无 await），因此多个并发任务在宏任务边界交替不会串改页码
        const drawOne = (k) => {
            const { def, catalogIndex } = targets[k];
            const canvas = document.createElement('canvas');
            canvas.width = Math.max(1, Math.round(W * scale));
            canvas.height = Math.max(1, Math.round(H * scale));
            const ctx = canvas.getContext('2d');
            const cardMeta = { ...meta, cardNo: catalogIndex + 1, cardTotal: catalog.length };
            currentRenderPage.no = catalogIndex + 1;
            currentRenderPage.total = catalog.length;
            currentRenderScope.text = scopeNoteForCard(reportData, def, cardMeta);
            ctx.save();
            ctx.scale(scale, scale);
            const filename = `${String(catalogIndex + 1).padStart(2, '0')}_${slugFilePart(def.fileSlug || def.name)}.${extName}`;
            try {
                if (def.kind === 'group' && groupExt) {
                    groupExt.renderCard(ctx, T, cardMeta, reportData, images, H, def);
                } else if (def.kind === 'duo' && ext) {
                    ext.renderDuo(ctx, T, cardMeta, reportData, formatter, images, H, def);
                } else if (def.kind === 'ext' && ext) {
                    ext.renderExtra(ctx, T, cardMeta, reportData, formatter, images, H, def);
                } else {
                    const renderer = CARD_RENDERERS[def.baseKey || def.id];
                    if (renderer) renderer(ctx, T, cardMeta, reportData, formatter, images, H);
                }
            } catch (cardErr) {
                if (options.strict) throw cardErr;
                console.error('[ReportExport] 单卡绘制异常已跳过', def.id, cardErr);
                drawBackground(ctx, T, W, H, 5);
                drawStandardHeader(ctx, T, W, 0, '卡片异常', def.name, '这一张数据渲染遇到问题，其余卡片不受影响');
                fillBox(ctx, 64, 250, W - 128, H - 400, 28, T.card, T);
                text(ctx, String(cardErr?.message || cardErr || '未知错误').slice(0, 48), W / 2, H / 2, { size: 22, color: T.muted, align: 'center', baseline: 'middle', maxWidth: W - 180 });
                drawFooter(ctx, T, W, H, cardMeta, catalogIndex + 1);
            }
            ctx.restore();
            results[k] = { id: def.id, index: catalogIndex, title: def.name, filename, canvas, def };
        };

        try {
            const workers = Array.from({ length: Math.min(concurrency, targets.length) }, async () => {
                while (true) {
                    if (typeof options.shouldStop === 'function' && options.shouldStop()) break;
                    const k = nextIdx++;
                    if (k >= targets.length) break;
                    drawOne(k);
                    const item = results[k];
                    doneCount += 1;
                    if (options.onProgress) options.onProgress(doneCount, targets.length);
                    if (typeof options.onCard === 'function') {
                        // 不阻塞绘制池等待 toBlob 编码：让后续卡片绘制与当前卡片编码并行进行
                        const cbPromise = Promise.resolve()
                            .then(() => options.onCard(item, doneCount, targets.length))
                            .catch(err => console.warn('[ReportExport] onCard 回调异常', err));
                        pendingCallbacks.add(cbPromise);
                        cbPromise.finally(() => pendingCallbacks.delete(cbPromise));
                    }
                    await yieldToUI();
                }
            });
            await Promise.all(workers);
            while (pendingCallbacks.size) {
                await Promise.all(Array.from(pendingCallbacks));
            }
        } finally {
            currentRenderPage.no = prevPage.no;
            currentRenderPage.total = prevPage.total;
            currentRenderScope.text = prevScopeText;
        }
        return results.filter(Boolean);
    }

    // ------------------------------------------------------------ 文件下载 / 压缩 / 剪贴板
    // 并行编码池：把 ImageBitmap 零拷贝转移给 Web Worker，在 OffscreenCanvas 里并行编码 PNG/JPG
    let encoderPool = null;
    function getEncoderPool() {
        if (encoderPool) return encoderPool;
        if (typeof Worker === 'undefined' || typeof OffscreenCanvas === 'undefined' || typeof createImageBitmap !== 'function') {
            encoderPool = false;
            return null;
        }
        try {
            const src = `
                let oc = null;
                self.onmessage = async (e) => {
                    const { id, bitmap, w, h, mime, quality } = e.data;
                    try {
                        if (!oc) oc = new OffscreenCanvas(w, h);
                        oc.width = w; oc.height = h;
                        const ctx = oc.getContext('2d');
                        ctx.drawImage(bitmap, 0, 0);
                        bitmap.close();
                        const opts = mime === 'image/png' ? { type: 'image/png' } : { type: mime, quality };
                        const blob = await oc.convertToBlob(opts);
                        self.postMessage({ id, blob });
                    } catch (err) {
                        try { bitmap.close(); } catch (_) {}
                        self.postMessage({ id, error: String((err && err.message) || err) });
                    }
                };
            `;
            const blob = new Blob([src], { type: 'application/javascript' });
            const scriptUrl = URL.createObjectURL(blob);
            const size = EXPORT_CONCURRENCY;
            const workers = [];
            for (let i = 0; i < size; i++) {
                const w = new Worker(scriptUrl);
                w._idle = true;
                w._pending = new Map();
                w.onmessage = (ev) => {
                    const { id, blob: outBlob, error } = ev.data || {};
                    const entry = w._pending.get(id);
                    w._pending.delete(id);
                    w._idle = true;
                    if (entry) {
                        if (error) entry.reject(new Error(error));
                        else entry.resolve(outBlob);
                    }
                    pumpEncoderQueue();
                };
                w.onerror = (err) => {
                    Array.from(w._pending.values()).forEach(p => p.reject(err instanceof Error ? err : new Error('worker error')));
                    w._pending.clear();
                    w._idle = true;
                };
                workers.push(w);
            }
            setTimeout(() => { try { URL.revokeObjectURL(scriptUrl); } catch (_) {} }, 5000);
            const queue = [];
            const pumpEncoderQueue = () => {
                for (const w of workers) {
                    if (!w._idle || !queue.length) continue;
                    const job = queue.shift();
                    w._idle = false;
                    w._pending.set(job.id, job);
                    try {
                        w.postMessage({ id: job.id, bitmap: job.bitmap, w: job.bw, h: job.bh, mime: job.mime, quality: job.quality }, [job.bitmap]);
                    } catch (err) {
                        w._idle = true;
                        w._pending.delete(job.id);
                        job.reject(err);
                        pumpEncoderQueue();
                    }
                }
            };
            encoderPool = { workers, queue, pumpEncoderQueue };
            return encoderPool;
        } catch (_) {
            encoderPool = false;
            return null;
        }
    }

    let encoderSeq = 1;
    async function encodeCanvasFast(canvas, format = 'png', quality = 0.94) {
        const mime = format === 'jpg' ? 'image/jpeg' : 'image/png';
        const pool = getEncoderPool();
        if (pool) {
            try {
                const bmp = await createImageBitmap(canvas);
                const outBlob = await new Promise((resolve, reject) => {
                    pool.queue.push({ id: encoderSeq++, bitmap: bmp, bw: canvas.width, bh: canvas.height, mime, quality, resolve, reject });
                    pool.pumpEncoderQueue();
                });
                if (outBlob && outBlob.size > 0) return outBlob;
            } catch (_) {
                // 失败回退主线程 toBlob（原 canvas 未销毁，可安全重编码）
            }
        }
        return canvasToBlob(canvas, format);
    }

    function canvasToBlob(canvas, format = 'png') {
        const mime = format === 'jpg' ? 'image/jpeg' : 'image/png';
        return new Promise(resolve => canvas.toBlob(b => resolve(b), mime, format === 'jpg' ? 0.94 : undefined));
    }
    function saveBlob(blob, filename) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { document.body.removeChild(a); URL.revokeObjectURL(url); }, 30000);
    }
    function toast(msg, type = 'success') {
        if (window.ChatAnalyzerApp?.toast) window.ChatAnalyzerApp.toast(msg, type);
        else {
            const host = document.getElementById('toast-host');
            if (host) {
                const div = document.createElement('div');
                div.className = `alert alert-${type === 'error' ? 'danger' : 'success'}`;
                div.style.cssText = 'position:fixed;right:24px;top:24px;z-index:40000;box-shadow:0 8px 24px rgba(0,0,0,.15)';
                div.textContent = msg;
                host.appendChild(div);
                setTimeout(() => div.remove(), 3000);
            } else alert(msg);
        }
    }

    function ensureScript(src, globalKey) {
        return new Promise((resolve, reject) => {
            if (globalKey && window[globalKey]) return resolve(window[globalKey]);
            const exist = document.querySelector(`script[src="${src}"]`);
            if (exist) {
                if (globalKey && window[globalKey]) return resolve(window[globalKey]);
                exist.addEventListener('load', () => resolve(globalKey ? window[globalKey] : true), { once: true });
                exist.addEventListener('error', reject, { once: true });
                return;
            }
            const s = document.createElement('script');
            s.src = src;
            s.onload = () => resolve(globalKey ? window[globalKey] : true);
            s.onerror = () => reject(new Error(`加载组件失败：${src}`));
            document.head.appendChild(s);
        });
    }

    // ------------------------------------------------------------ 弹窗状态与 UI
    const EXPORT_CONCURRENCY = 8; // 绘制并发数与编码 Worker 线程数统一为 8
    const DEFAULT_OPTIONS = {
        theme: 'editorial',
        catalogMode: 'nine',
        ratio: '1:1',
        scale: 2,
        format: 'png',
        concurrency: EXPORT_CONCURRENCY,
        privacy: 'real',
        nameMode: 'nickname',
        title: '',
        signature: '',
        selected: new Set()
    };

    let modalEl = null;
    let lightboxEl = null;
    let previewToken = 0;
    let previewTimer = null;
    const previewUrls = [];
    let currentReportCache = null;
    // 预览与高清导出的缓存（键中包含全部视觉与文案参数，切换设置自动命中不同键，无脏数据）
    const previewCache = new Map();     // key -> { url, blob }
    const exportBlobCache = new Map();  // key -> Promise<Blob>
    const lightboxCache = new Map();    // key -> { url }

    function reportFingerprint(data) {
        const bs = data?.basic_stats || {};
        return `${window.REPORT_ID || data?.report_id || ''}:${data?.period?.start_date || ''}:${data?.period?.end_date || ''}:${bs.total_messages || 0}`;
    }

    function previewCacheKey(cardId, data) {
        const o = DEFAULT_OPTIONS;
        const titlePart = (cardId === 'cover' || cardId === 'dCover') ? (o.title || '') : '';
        return `${reportFingerprint(data)}|${cardId}|${o.catalogMode}|${o.theme}|${o.ratio}|${o.privacy}|${o.nameMode}|${titlePart}|${o.signature || ''}|p0.5`;
    }

    function putPreviewCache(key, url, blob) {
        if (!previewCache.has(key)) previewCache.set(key, { url, blob });
        if (previewCache.size > 160) {
            const oldestKey = previewCache.keys().next().value;
            const oldest = previewCache.get(oldestKey);
            previewCache.delete(oldestKey);
            setTimeout(() => {
                try {
                    if (oldest?.url && !Array.from(document.querySelectorAll('img')).some(im => im.src === oldest.url)) {
                        URL.revokeObjectURL(oldest.url);
                    }
                } catch (_) {}
            }, 5000);
        }
    }

    function exportBlobCacheKey(cardId, data) {
        const o = DEFAULT_OPTIONS;
        const titlePart = (cardId === 'cover' || cardId === 'dCover') ? (o.title || '') : '';
        return `${reportFingerprint(data)}|${cardId}|${o.catalogMode}|${o.theme}|${o.ratio}|${o.scale}|${o.privacy}|${o.nameMode}|${titlePart}|${o.signature || ''}|${o.format}`;
    }

    function getExportBlob(key, factory) {
        if (exportBlobCache.has(key)) return exportBlobCache.get(key);
        const p = Promise.resolve().then(factory).catch(err => { exportBlobCache.delete(key); throw err; });
        exportBlobCache.set(key, p);
        if (exportBlobCache.size > 72) {
            exportBlobCache.delete(exportBlobCache.keys().next().value);
        }
        return p;
    }

    function canvasToThumbBlob(canvas) {
        // 预览缩略图使用 WebP：编码快、体积小；优先走 Worker 并行编码，失败回退主线程
        const pool = getEncoderPool();
        if (pool) {
            return (async () => {
                try {
                    const bmp = await createImageBitmap(canvas);
                    return await new Promise((resolve, reject) => {
                        pool.queue.push({ id: encoderSeq++, bitmap: bmp, bw: canvas.width, bh: canvas.height, mime: 'image/webp', quality: 0.86, resolve, reject });
                        pool.pumpEncoderQueue();
                    });
                } catch (_) {
                    return new Promise(resolve => {
                        try { canvas.toBlob(b => resolve(b || null), 'image/webp', 0.86); } catch (_) { resolve(null); }
                    });
                }
            })();
        }
        return new Promise(resolve => {
            try {
                canvas.toBlob(b => {
                    if (b) resolve(b);
                    else canvas.toBlob(b2 => resolve(b2), 'image/png');
                }, 'image/webp', 0.86);
            } catch (_) {
                resolve(null);
            }
        });
    }
    let activeTab = 'nine';
    let activeCatalog = [];
    let skeletonSignature = '';
    let blockSelection = new Set();
    let blockInitDone = false;
    let currentBlockCandidates = [];
    let currentThemeGroup = 'light';

    async function resolveReportData() {
        if (window.__CURRENT_REPORT_DATA__) return window.__CURRENT_REPORT_DATA__;
        if (currentReportCache) return currentReportCache;
        const rid = window.REPORT_ID;
        if (rid && rid !== 'inline') {
            const resp = await fetch(`/api/reports/${encodeURIComponent(rid)}`);
            const json = await resp.json();
            currentReportCache = json?.report_data || json?.data || json;
            return currentReportCache;
        }
        throw new Error('当前报告数据尚未加载完成，请稍候再试');
    }

    function syncActiveCatalog(data) {
        activeCatalog = getCatalog(data || currentReportCache || {}, DEFAULT_OPTIONS.catalogMode);
        return activeCatalog;
    }

    function ensureModal() {
        if (modalEl) return modalEl;
        modalEl = document.createElement('div');
        modalEl.id = 'imgExportModal';
        modalEl.className = 'img-export-modal';
        modalEl.hidden = true;
        modalEl.innerHTML = `
            <div class="img-export-backdrop" data-ie-close="1"></div>
            <div class="img-export-dialog" role="dialog" aria-modal="true" aria-label="导出图片中心">
                <div class="img-export-head">
                    <div>
                        <h4><i class="bi bi-image-fill" style="color:var(--primary)"></i> 导出图片中心</h4>
                        <p>浅色精美套图、全维度完整图集、双人专属卡片，以及原报告区块与整页长图导出</p>
                    </div>
                    <button type="button" class="img-export-close" data-ie-close="1" title="关闭"><i class="bi bi-x-lg"></i></button>
                </div>
                <div class="img-export-tabs">
                    <button type="button" class="img-export-tab active" data-ie-tab="nine"><i class="bi bi-palette-fill"></i>主题卡片套图</button>
                    <button type="button" class="img-export-tab" data-ie-tab="blocks"><i class="bi bi-layout-text-sidebar-reverse"></i>区块 / 长图导出</button>
                </div>
                <div class="img-export-body" id="ieBody">
                    <div id="iePaneNine"></div>
                    <div id="iePaneBlocks" hidden></div>
                </div>
            </div>`;
        document.body.appendChild(modalEl);
        modalEl.addEventListener('click', onModalClick);
        modalEl.addEventListener('change', onModalChange);
        modalEl.addEventListener('input', onModalInput);

        lightboxEl = document.createElement('div');
        lightboxEl.className = 'ie-lightbox';
        lightboxEl.hidden = true;
        lightboxEl.innerHTML = `
            <img alt="卡片大图预览">
            <div class="ie-lightbox-bar">
                <button type="button" class="btn btn-sm btn-outline-light" id="ieLightboxPrev" title="上一张"><i class="bi bi-chevron-left"></i></button>
                <span id="ieLightboxTitle"></span>
                <button type="button" class="btn btn-sm btn-outline-light" id="ieLightboxNext" title="下一张"><i class="bi bi-chevron-right"></i></button>
                <button type="button" class="btn btn-sm btn-primary" id="ieLightboxDownload"><i class="bi bi-download me-1"></i>下载这张</button>
                <button type="button" class="btn btn-sm btn-light" id="ieLightboxClose">关闭</button>
            </div>`;
        document.body.appendChild(lightboxEl);
        lightboxEl.addEventListener('click', e => {
            if (e.target === lightboxEl || e.target.closest('#ieLightboxClose')) { closeLightbox(); return; }
            if (e.target.closest('#ieLightboxPrev')) { stepLightbox(-1); return; }
            if (e.target.closest('#ieLightboxNext')) { stepLightbox(1); return; }
            if (e.target.closest('#ieLightboxDownload') && lightboxState.index >= 0) downloadSingle(activeCatalog[lightboxState.index]?.id);
        });
        document.addEventListener('keydown', e => {
            if (e.key === 'Escape') {
                if (groupPagesOverlayEl && !groupPagesOverlayEl.hidden) { closeGpxZoom(); return; }
                if (sheetOverlayEl && !sheetOverlayEl.hidden) { sheetOverlayEl.hidden = true; return; }
                if (lightboxEl && !lightboxEl.hidden) { closeLightbox(); return; }
                if (modalEl && !modalEl.hidden) close();
            } else if (lightboxEl && !lightboxEl.hidden && e.key === 'ArrowLeft') {
                stepLightbox(-1);
            } else if (lightboxEl && !lightboxEl.hidden && e.key === 'ArrowRight') {
                stepLightbox(1);
            }
        });

        renderNineSettings();
        renderNineSkeleton();
        renderBlocksTab();
        return modalEl;
    }

    const lightboxState = { index: -1, url: '' };

    function renderNineSettings() {
        const pane = document.getElementById('iePaneNine');
        if (!pane) return;
        const lightThemes = Object.values(THEMES).filter(t => !t.dark);
        const darkThemes = Object.values(THEMES).filter(t => t.dark);
        const themeBtnHtml = t => `
            <button type="button" class="ie-theme-btn ${DEFAULT_OPTIONS.theme === t.key ? 'active' : ''}" data-ie-theme="${t.key}" title="${t.name}">
                <div class="ie-theme-swatch" style="background:${t.swatch}"></div>
                <span class="ie-theme-name">${t.name}<em class="ie-theme-tag">${t.dark ? '深' : '浅'}</em></span>
            </button>`;
        const themeFilterHtml = `
            <div id="ieThemePickerBox">
                <div class="ie-theme-filter">
                    <button type="button" class="${currentThemeGroup === 'light' ? 'active' : ''}" data-ie-tgroup="light">浅色（${lightThemes.length}）</button>
                    <button type="button" class="${currentThemeGroup === 'dark' ? 'active' : ''}" data-ie-tgroup="dark">深色（${darkThemes.length}）</button>
                </div>
                <div class="ie-theme-grid">${(currentThemeGroup === 'light' ? lightThemes : darkThemes).map(themeBtnHtml).join('')}</div>
            </div>`;

        const data = currentReportCache || window.__CURRENT_REPORT_DATA__ || {};
        const isDuo = Boolean(data.report_type === 'duo' || data.participants);
        const isGroup = isGroupReportData(data);
        if (isGroup) {
            const pageList = [
                ['01', '封面与全群核心数据', '年鉴刊头与导语、与界面一致的 8 项核心数据、群聊年鉴小档案'],
                ['02', '群友荣耀榜（上）', '发言 / 码字 / 全勤 / 深夜四张完整榜单（细线双栏排布）'],
                ['03', '群友荣耀榜（下）+ 每月话事人', '早起 / 连发 / 斗图三榜 + 12 个月话事人与当月占比'],
                ['04', '时间节奏 · 消息类型 · 高光时刻', '24 小时与星期、消息类型分布（与网页饼图严格对应）、逐月、热力日历、高光'],
                ['05', '群聊词云与口径说明', '水平衬线词云、潜水围观团（如有）、宽松行距的统计口径说明']
            ];
            pane.innerHTML = `
                <div class="ie-nine-layout">
                    <aside class="ie-settings">
                        <div>
                            <span class="ie-field-label">群年报图片 · 一键生成 5 张长图</span>
                            <p class="ie-scope-desc">内容与网页版群报告完全一致（7 大榜单全部入榜者、每月话事人、时间节奏、热力日历、高光时刻、词云、潜水团），不含「我的」专属板块。生成后由 Python 直接写入本地目录「导出图片/群聊年报/…」，并可在右侧预览、点击放大。</p>
                        </div>
                        <div>
                            <span class="ie-field-label">卡片配色主题（默认浅色）</span>
                            ${themeFilterHtml}
                        </div>
                        <div>
                            <label class="ie-field-label" for="iePrivacy">群友昵称与头像（分享前请核对）</label>
                            <select class="form-select" id="iePrivacy">
                                <option value="real" ${DEFAULT_OPTIONS.privacy === 'real' ? 'selected' : ''}>真实群昵称 + 真实群友头像（优先群名片）</option>
                                <option value="initial" ${DEFAULT_OPTIONS.privacy === 'initial' ? 'selected' : ''}>首字色块头像（不加载图片）</option>
                                <option value="mask" ${DEFAULT_OPTIONS.privacy === 'mask' ? 'selected' : ''}>隐藏群友昵称与头像（仍含群名和词云）</option>
                            </select>
                            <p class="ie-scope-desc mb-0 mt-1">名字由后端固定解析：${data.group_info?.platform === 'qq' ? 'QQ群名片/群昵称 ＞ QQ原昵称（不使用好友备注）' : '群名片（群昵称）＞ 微信原昵称（不用备注改动）'}。</p>
                        </div>
                        <div style="padding:12px;border-radius:14px;background:var(--surface-2);border:1px solid var(--border)">
                            <div class="form-check form-switch mb-2">
                                <input class="form-check-input" type="checkbox" id="ieLongPosterJpg" checked>
                                <label class="form-check-label small" for="ieLongPosterJpg">用 JPG 保存（文件更小，微信直接发图更清晰）</label>
                            </div>
                            <button type="button" class="btn btn-success fw-bold w-100" id="ieGroupPagesBtn"><i class="bi bi-download me-1"></i>生成 5 张群年报图片并保存到本地</button>
                            <p class="ie-scope-desc mb-0 mt-2">无需下载压缩包：生成后直接写入本地文件夹，并在此处显示预览。</p>
                        </div>
                        <div class="ie-settings-actions">
                            <div class="ie-status" id="ieStatus">点击上方按钮生成 5 张群年报长图</div>
                        </div>
                    </aside>
                    <div>
                        <div class="ie-preview-head">
                            <div><strong>群年报图片 · 共 5 张长图</strong><small>每张 1080px 宽 · 行距舒展 · 包含全部群聊内容</small></div>
                        </div>
                        <div id="gpxPlanArea">
                            <div class="gpx-plan">
                                ${pageList.map(pg => `
                                    <div class="gpx-plan-item">
                                        <span class="gpx-plan-no">${pg[0]}</span>
                                        <div><strong>${pg[1]}</strong><small>${pg[2]}</small></div>
                                    </div>`).join('')}
                            </div>
                            <p class="gpx-plan-tip"><i class="bi bi-info-circle me-1"></i>整份群年报拆成 5 张连贯长图：每张 1080px 宽、竖向长图，发到群里可连续滑动查看，不会出现一张超长图被压缩模糊的问题。</p>
                        </div>
                        <div id="gpxResultArea" hidden></div>
                    </div>
                </div>`;
            return;
        }
        const fullCount = data.basic_stats || data.participants ? getCatalog(data, 'full').length : '全部';
        const nineCount = getCatalog(data, 'nine').length;
        const isNine = DEFAULT_OPTIONS.catalogMode === 'nine';
        const scopeDesc = isGroup
            ? (isNine
                ? `群聊精选九图（群昵称优先）：封面群像、核心数据、发言榜 Top10、特色称号、每月话事人、我的群内成绩单、全群节奏、热力日历、全群词云。九宫格适合直接发回群里；也可点击下方「生成群年报长图」拼成一整张纵向长图。`
                : `在精选 9 张后追加昼夜双峰榜、连发与斗图榜、码字与全勤榜、高光时刻明细${(data.silent_members_preview || []).length ? '、潜水围观团头像墙' : ''}。长图同样包含群友荣誉、称号、话事人、我的群报、节奏曲线、热力日历、词云与口径页脚。`) + ' 每张卡片页脚均已用小字标注对应统计口径。'
            : isNine
                ? (isDuo
                    ? `双人专属 ${nineCount} 图：封面名片、双方画像、24 小时曲线、月度走势、星期默契、回复与话轮彩带、消息成分、共同词云、高光时刻。`
                    : `精选九图适合直接发朋友圈九宫格；已在卡片内融入月度平台占比、发/收构成、双方高频词对比与周月摘要。`)
                : (isDuo
                    ? `在双人专属 9 张之后追加 24 小时逐时明细表、月度分布明细表${hasAiBlock(data) ? ' 与 AI 深度解读' : ''}，逐字段覆盖双人报告。`
                    : `核心九图排在最前（第 4 张自动扩展为双栏 Top20），第 10–11 张为新增的水群专题卡，随后追加平台收发明细、24 小时平台/方向、周趋势、全部 6 大榜单、挚友与回复榜、词云、句长极值与月度明细${hasAiBlock(data) ? '、AI 深度解读' : ''}。`) + ' 每张卡片页脚均已用小字标注对应的统计口径（私聊/群聊范围、条数与字数口径等）。';

        pane.innerHTML = `
            <div class="ie-nine-layout">
                <aside class="ie-settings">
                    <div>
                        <span class="ie-field-label">导出内容范围（覆盖度）</span>
                        <div class="ie-seg" data-ie-seg="catalogMode">
                            <button type="button" data-val="nine" class="${isNine ? 'active' : ''}">精选 ${nineCount} 图</button>
                            <button type="button" data-val="full" class="${!isNine ? 'active' : ''}">完整全维度（${fullCount} 张）</button>
                        </div>
                        <p class="ie-scope-desc">${scopeDesc}</p>
                    </div>
                    <div>
                        <span class="ie-field-label">卡片配色主题（默认浅色）</span>
                        ${themeFilterHtml}
                    </div>
                    <div>
                        <span class="ie-field-label">画幅比例（九宫格推荐方形）</span>
                        <div class="ie-seg" data-ie-seg="ratio">
                            <button type="button" data-val="1:1" class="${DEFAULT_OPTIONS.ratio === '1:1' ? 'active' : ''}">方形 1:1</button>
                            <button type="button" data-val="3:4" class="${DEFAULT_OPTIONS.ratio === '3:4' ? 'active' : ''}">竖版 3:4</button>
                        </div>
                    </div>
                    <div>
                        <span class="ie-field-label">导出清晰度</span>
                        <div class="ie-seg" data-ie-seg="scale">
                            <button type="button" data-val="1" class="${DEFAULT_OPTIONS.scale === 1 ? 'active' : ''}">标准 1080px</button>
                            <button type="button" data-val="2" class="${DEFAULT_OPTIONS.scale === 2 ? 'active' : ''}">超清 2160px</button>
                        </div>
                    </div>
                    <div>
                        <span class="ie-field-label">图片格式</span>
                        <div class="ie-seg" data-ie-seg="format">
                            <button type="button" data-val="png" class="${DEFAULT_OPTIONS.format === 'png' ? 'active' : ''}">PNG 无损</button>
                            <button type="button" data-val="jpg" class="${DEFAULT_OPTIONS.format === 'jpg' ? 'active' : ''}">JPG 轻便</button>
                        </div>
                    </div>
                    <div ${isGroup ? 'hidden' : ''}>
                        <span class="ie-field-label">好友名称显示（不用真实姓名就点「原昵称」）</span>
                        <div class="ie-seg" data-ie-seg="nameMode">
                            <button type="button" data-val="nickname" class="${DEFAULT_OPTIONS.nameMode !== 'real_name' ? 'active' : ''}">使用原昵称</button>
                            <button type="button" data-val="real_name" class="${DEFAULT_OPTIONS.nameMode === 'real_name' ? 'active' : ''}">备注 / 真实姓名</button>
                        </div>
                    </div>
                    <div>
                        <label class="ie-field-label" for="iePrivacy">${isGroup ? '群友昵称与头像（分享前请核对）' : '好友头像与隐私'}</label>
                        <select class="form-select" id="iePrivacy">
                            <option value="real" ${DEFAULT_OPTIONS.privacy === 'real' ? 'selected' : ''}>${isGroup ? '真实群昵称 + 真实群友头像（优先群名片）' : '真实头像（排行榜默认）'}</option>
                            <option value="initial" ${DEFAULT_OPTIONS.privacy === 'initial' ? 'selected' : ''}>首字色块头像（不加载图片）</option>
                            <option value="mask" ${DEFAULT_OPTIONS.privacy === 'mask' ? 'selected' : ''}>隐藏好友昵称与头像（请核对词云与原文）</option>
                        </select>
                        ${isGroup ? `<p class="ie-scope-desc mb-0 mt-1">名字由后端固定解析：${data.group_info?.platform === 'qq' ? 'QQ群名片/群昵称 ＞ QQ原昵称（不使用好友备注）' : '群名片（群昵称）＞ 微信原昵称（不用备注改动）'}；你本人也显示群内昵称。此处“脱敏”会把所有人替换为“群友A、群友B…”。</p>` : ''}
                    </div>
                    <div>
                        <label class="ie-field-label" for="ieTitle">卡片顶部标题（可自定义）</label>
                        <input type="text" class="form-control" id="ieTitle" maxlength="30" placeholder="留空自动使用默认标题" value="${escapeHtml(DEFAULT_OPTIONS.title)}">
                    </div>
                    <div>
                        <label class="ie-field-label" for="ieSignature">右下角落款签名（可自定义）</label>
                        <input type="text" class="form-control" id="ieSignature" maxlength="24" placeholder="留空使用默认页脚" value="${escapeHtml(DEFAULT_OPTIONS.signature)}">
                    </div>
                    ${isGroup ? `
                    <div style="padding:12px;border-radius:14px;background:var(--surface-2);border:1px solid var(--border)">
                        <span class="ie-field-label" style="color:var(--primary);font-weight:800">🧵 发群专用 · 群年报长图</span>
                        <div class="form-check form-switch mb-2">
                            <input class="form-check-input" type="checkbox" id="ieLongPosterJpg" checked>
                            <label class="form-check-label small" for="ieLongPosterJpg">用 JPG 导出（文件更小，微信直接发图不压缩画质模糊）</label>
                        </div>
                        <button type="button" class="btn btn-success fw-bold w-100" id="ieGroupLongPosterBtn"><i class="bi bi-view-stacked me-1"></i>生成并预览群年报长图</button>
                        <p class="ie-scope-desc mb-0 mt-2">原生整幅绘制：封面、Top10、称号、话事人、我的成绩、节奏曲线、热力日历、词云与口径页脚合为一张图。</p>
                    </div>` : ''}
                    <div class="ie-settings-actions">
                        <div class="ie-status" id="ieStatus">正在准备预览…</div>
                        <button type="button" class="btn btn-success fw-bold" id="ieExportLocalBtn"><i class="bi bi-folder-check me-1"></i>保存选中图片到本地文件夹</button>
                        <p class="ie-scope-desc mb-0" style="font-size:12px">由 Python 直接写入本地「导出图片/个人年报/…」目录，无需下载压缩包；在右侧勾选卡片后即可导出。</p>
                        <div class="d-flex gap-2 mt-1">
                            <button type="button" class="btn btn-outline-secondary btn-sm flex-fill" id="ieDownloadZip"><i class="bi bi-file-earmark-zip me-1"></i><span id="ieZipLabel">打包 ZIP</span></button>
                            <button type="button" class="btn btn-outline-secondary btn-sm flex-fill" id="ieDownloadSeq"><i class="bi bi-images me-1"></i>逐张下载</button>
                        </div>
                    </div>
                </aside>
                <div>
                    <div class="ie-preview-head">
                        <div><strong id="iePreviewTitle">${isNine ? '九图实时预览' : '完整全维度预览'}</strong><small id="iePreviewCount"></small></div>
                        <div class="ie-pick-btns">
                            <button type="button" class="btn btn-sm btn-success" id="ieExportLocalTopBtn" title="把勾选的卡片直接写入本地文件夹"><i class="bi bi-folder-check me-1"></i>导出选中到本地</button>
                            <button type="button" class="btn btn-sm btn-outline-primary" id="ieSheetBtn" title="把全部核心卡片拼成一张 3×3 总览大图"><i class="bi bi-grid-3x3 me-1"></i>九图合一总览</button>
                            <button type="button" class="btn btn-sm btn-outline-secondary" id="ieSelectAll">全选</button>
                            <button type="button" class="btn btn-sm btn-outline-secondary" id="ieSelectNone">清空</button>
                            ${!isNine ? '<button type="button" class="btn btn-sm btn-outline-primary" id="ieCoreOnly">只选核心九图</button>' : ''}
                            ${data.group_analysis ? '<button type="button" class="btn btn-sm btn-outline-success" id="ieWaterOnly" title="自动切到全维度并只勾选 2 张水群专题卡">只选水群 2 张</button>' : ''}
                        </div>
                    </div>
                    <div id="gpxResultArea" hidden></div>
                    <div class="ie-grid" id="ieCardGrid"></div>
                </div>
            </div>`;
    }

    function hasAiBlock(data) {
        const ai = data && data.ai_analysis;
        if (!ai || typeof ai !== 'object') return false;
        return Object.values(ai).some(v => v != null && String(typeof v === 'object' ? JSON.stringify(v) : v).trim().length > 0);
    }

    function catalogSignature(catalog) {
        return `${DEFAULT_OPTIONS.catalogMode}|${catalog.map(d => d.id).join(',')}`;
    }

    function renderNineSkeleton() {
        const grid = document.getElementById('ieCardGrid');
        if (!grid) return;
        grid.innerHTML = activeCatalog.map((def, i) => `
            <div class="ie-card-item ${DEFAULT_OPTIONS.selected.has(def.id) ? '' : 'excluded'}" data-ie-card="${def.id}" id="ieCardItem${i}">
                <div class="ie-card-thumb" data-ie-zoom="${i}">
                    <label class="ie-card-check" onclick="event.stopPropagation()">
                        <input type="checkbox" data-ie-check="${def.id}" ${DEFAULT_OPTIONS.selected.has(def.id) ? 'checked' : ''}> 导出
                    </label>
                    <div class="ie-thumb-loading">
                        <span class="spinner-border spinner-border-sm me-2"></span>排队绘制
                    </div>
                </div>
                <div class="ie-card-foot">
                    <div class="ie-card-name" title="${escapeHtml(def.name)}">${String(i + 1).padStart(2, '0')} · ${escapeHtml(def.name)}${def.isCore === false ? '<em class="ie-ext-badge">扩展</em>' : ''}</div>
                    <div class="ie-card-btns">
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-ie-single="${i}" title="仅下载这一张"><i class="bi bi-download"></i>这张</button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-ie-copy="${i}" title="复制图片到剪贴板"><i class="bi bi-clipboard"></i></button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-ie-zoom="${i}" title="大图预览"><i class="bi bi-arrows-fullscreen"></i></button>
                    </div>
                </div>
            </div>`).join('');
        skeletonSignature = catalogSignature(activeCatalog);
    }

    function refreshCheckUi() {
        const idsInCatalog = new Set(activeCatalog.map(d => d.id));
        activeCatalog.forEach((def, i) => {
            const checked = DEFAULT_OPTIONS.selected.has(def.id);
            const item = modalEl?.querySelector(`#ieCardItem${i}`);
            if (item) item.classList.toggle('excluded', !checked);
            const input = modalEl?.querySelector(`[data-ie-check="${CSS.escape ? CSS.escape(def.id) : def.id}"]`);
            if (input) input.checked = checked;
        });
        let count = 0;
        DEFAULT_OPTIONS.selected.forEach(id => { if (idsInCatalog.has(id)) count++; });
        const label = document.getElementById('ieZipLabel');
        if (label) label.textContent = `打包下载选中 ${count} 张（ZIP）`;
        const cnt = document.getElementById('iePreviewCount');
        if (cnt) cnt.textContent = `共 ${activeCatalog.length} 张 · 已勾选 ${count} 张 · 点击缩略图看大图`;
        const pTitle = document.getElementById('iePreviewTitle');
        if (pTitle) pTitle.textContent = DEFAULT_OPTIONS.catalogMode === 'nine' ? '实时预览' : '完整套图实时预览';
    }

    function updatePreviewThumb(cardId, canvas) {
        const idx = activeCatalog.findIndex(d => d.id === cardId);
        if (idx < 0) return null;
        const item = document.getElementById(`ieCardItem${idx}`);
        if (!item) return null;
        return item.querySelector('.ie-card-thumb');
    }

    function applyThumbUrl(thumb, url, altText) {
        if (!thumb) return;
        const checkLabel = thumb.querySelector('.ie-card-check');
        thumb.innerHTML = '';
        if (checkLabel) thumb.appendChild(checkLabel);
        const img = document.createElement('img');
        img.src = url;
        img.alt = altText || '';
        thumb.appendChild(img);
    }

    async function refreshPreviews() {
        const d0 = currentReportCache || window.__CURRENT_REPORT_DATA__ || {};
        if (isGroupReportData(d0)) return;
        const token = ++previewToken;
        const status = document.getElementById('ieStatus');
        clearTimeout(previewTimer);
        try {
            const data = await resolveReportData();
            if (token !== previewToken) return;
            currentReportCache = data;
            const catalog = syncActiveCatalog(data);
            if (catalogSignature(catalog) !== skeletonSignature || !document.getElementById('ieCardGrid')?.children.length) {
                renderNineSkeleton();
            } else {
                refreshCheckUi();
            }

            // 1) 先秒贴已缓存的预览缩略图，未命中的再并发绘制
            const missingIds = [];
            catalog.forEach(cardDef => {
                const hit = previewCache.get(previewCacheKey(cardDef.id, data));
                if (hit) {
                    applyThumbUrl(updatePreviewThumb(cardDef.id), hit.url, cardDef.name);
                } else {
                    missingIds.push(cardDef.id);
                }
            });
            const readyLabel = () => `预览已就绪 · 共 ${activeCatalog.length} 张（当前导出为 ${DEFAULT_OPTIONS.scale === 2 ? '2160px 超清' : '1080px 标准'} ${DEFAULT_OPTIONS.format.toUpperCase()}）`;
            if (!missingIds.length) {
                if (status) status.textContent = readyLabel();
                return;
            }
            if (status) status.textContent = `并发绘制预览中 0/${missingIds.length}（另有 ${catalog.length - missingIds.length} 张已秒开缓存）…`;

            let shownDone = 0;
            await renderCards(data, {
                ...DEFAULT_OPTIONS,
                scale: 0.5,
                format: 'png',
                concurrency: EXPORT_CONCURRENCY,
                only: missingIds,
                shouldStop: () => token !== previewToken,
                onCard: (card) => {
                    const key = previewCacheKey(card.id, data);
                    return canvasToThumbBlob(card.canvas).then(blob => {
                        if (token !== previewToken || !blob) return;
                        const existing = previewCache.get(key);
                        const url = existing ? existing.url : URL.createObjectURL(blob);
                        putPreviewCache(key, url, blob);
                        if (token !== previewToken) return;
                        applyThumbUrl(updatePreviewThumb(card.id), url, card.title);
                        shownDone += 1;
                        if (status && token === previewToken) {
                            status.textContent = `并发绘制预览 ${shownDone}/${missingIds.length}（4 路并行）：${card.title}`;
                        }
                    });
                }
            });
            if (token !== previewToken) return;
            if (status) status.textContent = readyLabel();
            refreshCheckUi();
        } catch (err) {
            if (token !== previewToken) return;
            console.error('[ReportExport] 预览失败', err);
            if (status) status.textContent = `预览失败：${err.message || err}`;
        }
    }

    function schedulePreview() {
        const d = currentReportCache || window.__CURRENT_REPORT_DATA__ || {};
        if (isGroupReportData(d)) return; // 群报告为单按钮 5 张长图模式，无实时卡片预览
        const resultArea = document.getElementById('gpxResultArea');
        if (resultArea && !resultArea.hidden) clearSavedExportPreview();
        clearTimeout(previewTimer);
        previewTimer = setTimeout(() => refreshPreviews(), 240);
    }

    // ------------------------------------------------------------ 区块 / 子卡片 / 整页长图
    function renderBlocksTab() {
        const pane = document.getElementById('iePaneBlocks');
        if (!pane) return;
        const scopeSel = document.getElementById('ieBlockScope')?.value || 'sections';
        const host = document.getElementById('reportViewContent') || document.querySelector('.report-content');
        const candidates = discoverBlocks(host, scopeSel === 'subcards');
        currentBlockCandidates = candidates;
        if (!blockInitDone) {
            blockSelection.clear();
            candidates.filter(b => b.kind !== 'sub').forEach(b => blockSelection.add(b.key));
            blockInitDone = true;
        }
        pane.innerHTML = `
            <div class="ie-block-toolbar">
                <div>
                    <strong style="font-size:14px">按原报告排版导出区块、细分榜单或整份长图</strong>
                    <div class="text-muted small mt-1">直接截取当前网页区块（保留原图表、头像与词云），并自动展开内部滚动列表；超长页面自动切片防浏览器画布溢出</div>
                </div>
                <div class="d-flex align-items-center gap-2 flex-wrap">
                    <select class="form-select form-select-sm" id="ieBlockScope" style="width:auto" title="区块粒度">
                        <option value="sections" ${scopeSel === 'sections' ? 'selected' : ''}>粒度：报告大区块</option>
                        <option value="subcards" ${scopeSel === 'subcards' ? 'selected' : ''}>粒度：含子卡片（榜单/洞察/图表）</option>
                    </select>
                    <select class="form-select form-select-sm" id="ieBlockScale" style="width:auto">
                        <option value="1.5">清晰度：高清 1.5x</option>
                        <option value="2">清晰度：超清 2x</option>
                        <option value="1">清晰度：标准 1x</option>
                    </select>
                    <select class="form-select form-select-sm" id="ieBlockFormat" style="width:auto">
                        <option value="png">PNG</option>
                        <option value="jpg">JPG</option>
                    </select>
                </div>
            </div>
            <div class="ie-block-actions mb-3">
                <button type="button" class="btn btn-sm btn-primary" id="ieBlockExportBtn"><i class="bi bi-download me-1"></i>导出选中区块</button>
                <button type="button" class="btn btn-sm btn-success" id="ieLongImageBtn"><i class="bi bi-file-image me-1"></i>导出整份报告长图（自动分段）</button>
                <button type="button" class="btn btn-sm btn-outline-secondary" id="ieBlockPickSections">仅选大区块</button>
                <button type="button" class="btn btn-sm btn-outline-secondary" id="ieBlockPickSubs" ${scopeSel !== 'subcards' ? 'disabled' : ''}>全选子卡片</button>
                <button type="button" class="btn btn-sm btn-outline-secondary" id="ieBlockAll">全选列表</button>
                <button type="button" class="btn btn-sm btn-outline-secondary" id="ieBlockNone">清空</button>
            </div>
            <div class="ie-block-list" id="ieBlockList">
                ${candidates.length ? candidates.map(b => `
                    <label class="ie-block-item ${b.kind === 'sub' ? 'is-sub' : ''}">
                        <input type="checkbox" value="${escapeHtml(b.key)}" data-ie-block="1" ${blockSelection.has(b.key) ? 'checked' : ''}>
                        <span>${b.kind === 'hero' ? '🖼 ' : b.kind === 'sub' ? '↳ ' : '📋 '}${escapeHtml(b.label)}</span>
                        <small>${b.kind === 'sub' ? '子卡 · ' : ''}${b.height}px</small>
                    </label>`).join('') : '<div class="text-muted">未找到可导出的区块，请确认报告已加载完成。</div>'}
            </div>
            <div class="ie-status mt-3" id="ieBlockStatus"></div>`;

        pane.querySelector('#ieBlockScope')?.addEventListener('change', () => {
            renderBlocksTab();
        });
        pane.querySelector('#ieBlockExportBtn')?.addEventListener('click', exportSelectedBlocks);
        pane.querySelector('#ieLongImageBtn')?.addEventListener('click', exportLongImage);
        const setAll = (mode) => {
            const boxes = Array.from(pane.querySelectorAll('[data-ie-block]'));
            if (mode === 'toggle') {
                const allChecked = boxes.every(b => b.checked);
                boxes.forEach(b => { b.checked = !allChecked; b.checked ? blockSelection.add(b.value) : blockSelection.delete(b.value); });
            } else if (mode === 'none') {
                blockSelection.clear();
                boxes.forEach(b => { b.checked = false; });
            } else if (mode === 'sections') {
                blockSelection.clear();
                currentBlockCandidates.filter(b => b.kind !== 'sub').forEach(b => blockSelection.add(b.key));
                boxes.forEach(b => { b.checked = blockSelection.has(b.value); });
            } else if (mode === 'subs') {
                blockSelection.clear();
                currentBlockCandidates.filter(b => b.kind === 'sub').forEach(b => blockSelection.add(b.key));
                boxes.forEach(b => { b.checked = blockSelection.has(b.value); });
            }
        };
        pane.querySelector('#ieBlockAll')?.addEventListener('click', () => setAll('toggle'));
        pane.querySelector('#ieBlockNone')?.addEventListener('click', () => setAll('none'));
        pane.querySelector('#ieBlockPickSections')?.addEventListener('click', () => setAll('sections'));
        pane.querySelector('#ieBlockPickSubs')?.addEventListener('click', () => setAll('subs'));
    }

    function discoverBlocks(host, includeSubcards = false) {
        const result = [];
        if (!host) return result;
        const hero = host.querySelector('.report-hero');
        if (hero) result.push({ el: hero, label: '报告封面头图', kind: 'hero', key: 'hero', height: Math.round(hero.offsetHeight) });
        const sections = Array.from(host.querySelectorAll('section.report-section')).filter(sec => !sec.parentElement?.closest('section.report-section'));
        sections.forEach((sec, idx) => {
            const h = sec.querySelector('.section-title h4, h4, h5');
            const label = h ? h.textContent.trim() : `报告区块 ${idx + 1}`;
            result.push({ el: sec, label, kind: 'section', key: `sec_${idx}`, height: Math.round(sec.offsetHeight) });
            if (includeSubcards) {
                const subs = Array.from(sec.querySelectorAll('.insight-card, .rank-board-card, .wordcloud-card, .report-chart-card, .calendar-card, .duo-participant-card'))
                    .filter(el => !el.parentElement?.closest('.insight-card, .rank-board-card, .wordcloud-card, .report-chart-card, .calendar-card, .duo-participant-card'));
                subs.forEach((sub, si) => {
                    const sh = sub.querySelector('h5, .calendar-card-head h4, .calendar-card-head strong, .section-title');
                    const subLabel = sh ? sh.textContent.trim().replace(/\s+/g, ' ').slice(0, 36) : `${label} 子卡 ${si + 1}`;
                    result.push({ el: sub, label: `${label} · ${subLabel}`, kind: 'sub', key: `sub_${idx}_${si}`, height: Math.round(sub.offsetHeight) });
                });
            }
        });
        return result;
    }

    function blockCloneCleanup(doc, bg) {
        doc.querySelectorAll('.calendar-random-btn, .calendar-detail-close, .screen-hint, .calendar-hint, [data-open-export-water], .img-export-fab, [data-export-hide], .raw-report, .report-hero .btn, #wordSentencesModal, #imgExportModal').forEach(el => { el.style.display = 'none'; });
        doc.querySelectorAll('.table-responsive, .calendar-scroll, .insight-list, .rank-board-list, .wordcloud, .detail-grid').forEach(el => {
            el.style.maxHeight = 'none';
            el.style.height = 'auto';
            el.style.overflow = 'visible';
        });
        if (bg) {
            const root = doc.querySelector('.report-rendered') || doc.body;
            root.style.background = bg;
        }
    }

    async function captureBlockElement(el, scale, bg, format) {
        const html2canvas = await ensureScript('/static/vendor/html2canvas.min.js', 'html2canvas');
        const canvas = await html2canvas(el, {
            scale,
            useCORS: true,
            backgroundColor: bg,
            logging: false,
            windowWidth: Math.max(document.documentElement.clientWidth, 1200),
            onclone: doc => blockCloneCleanup(doc, bg)
        });
        const blob = await canvasToBlob(canvas, format);
        const out = canvas;
        // 释放离屏画布内存
        canvas.width = 1;
        canvas.height = 1;
        void out;
        return blob;
    }

    function currentBlockBg() {
        const bgVar = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
        if (bgVar) return bgVar;
        const bodyBg = getComputedStyle(document.body).backgroundColor;
        if (bodyBg && bodyBg !== 'rgba(0, 0, 0, 0)') return bodyBg;
        return document.documentElement.getAttribute('data-bs-theme') === 'dark' ? '#0b1120' : '#f5f7fc';
    }

    async function exportSelectedBlocks() {
        const status = document.getElementById('ieBlockStatus');
        const host = document.getElementById('reportViewContent') || document.querySelector('.report-content');
        const scopeVal = document.getElementById('ieBlockScope')?.value || 'sections';
        const all = discoverBlocks(host, scopeVal === 'subcards');
        const picked = all.filter(b => blockSelection.has(b.key));
        if (!picked.length) { status.textContent = '请先勾选至少一个区块'; return; }
        const fmtVal = document.getElementById('ieBlockFormat')?.value || 'png';
        const ext = fmtVal === 'jpg' ? 'jpg' : 'png';
        status.textContent = '正在准备截图组件…';
        try {
            await ensureScript('/static/vendor/html2canvas.min.js', 'html2canvas');
            const scale = Number(document.getElementById('ieBlockScale')?.value || 1.5);
            const bg = currentBlockBg();
            const outputs = [];
            for (let i = 0; i < picked.length; i++) {
                const item = picked[i];
                status.textContent = `正在截图 ${i + 1}/${picked.length}：${item.label}…`;
                await new Promise(r => setTimeout(r, 30));
                const blob = await captureBlockElement(item.el, scale, bg, fmtVal);
                const safeLabel = item.label.replace(/[\\/:*?"<>|↳📋🖼]/g, '_').replace(/\s+/g, '').slice(0, 36);
                outputs.push({ filename: `${String(i + 1).padStart(2, '0')}_${safeLabel}.${ext}`, blob });
            }
            if (outputs.length === 1) {
                saveBlob(outputs[0].blob, outputs[0].filename);
                status.textContent = `已导出：${outputs[0].filename}`;
            } else {
                status.textContent = '正在打包 ZIP…';
                const JSZip = await ensureScript('/static/vendor/jszip.min.js', 'JSZip');
                const zip = new JSZip();
                outputs.forEach(o => zip.file(o.filename, o.blob));
                const zipBlob = await zip.generateAsync({ type: 'blob', compression: 'DEFLATE' });
                saveBlob(zipBlob, `报告区块导出_${outputs.length}张.zip`);
                status.textContent = `已打包导出 ${outputs.length} 个区块（ZIP）`;
            }
            toast('区块图片导出完成');
        } catch (err) {
            status.textContent = `导出失败：${err.message || err}`;
            toast(`区块导出失败：${err.message || err}`, 'error');
        }
    }

    async function exportLongImage() {
        const status = document.getElementById('ieBlockStatus');
        const host = document.getElementById('reportViewContent') || document.querySelector('.report-content');
        const source = host?.querySelector('.report-rendered') || host;
        if (!source) { status.textContent = '未找到报告主体内容'; return; }
        const fmtVal = document.getElementById('ieBlockFormat')?.value || 'png';
        const ext = fmtVal === 'jpg' ? 'jpg' : 'png';
        const scale = Math.min(1.5, Number(document.getElementById('ieBlockScale')?.value || 1.5));
        const bg = currentBlockBg();
        let wrapper = null;
        status.textContent = '正在准备整页离屏排版…';
        try {
            await ensureScript('/static/vendor/html2canvas.min.js', 'html2canvas');
            const html2canvas = window.html2canvas;
            wrapper = document.createElement('div');
            wrapper.className = 'ie-long-capture-wrapper';
            wrapper.style.cssText = `position:fixed;left:-20000px;top:0;width:1180px;background:${bg};z-index:-1;padding:0;`;
            const clone = source.cloneNode(true);
            clone.querySelectorAll('details.raw-report, button, .img-export-fab').forEach(el => el.remove());
            wrapper.appendChild(clone);
            document.body.appendChild(wrapper);

            status.textContent = '正在渲染整份报告长图（包含全部图表与榜单，需要十几秒）…';
            await new Promise(r => setTimeout(r, 80));
            const fullCanvas = await html2canvas(wrapper, {
                scale,
                useCORS: true,
                backgroundColor: bg,
                logging: false,
                width: 1180,
                windowWidth: 1180,
                onclone: doc => blockCloneCleanup(doc, bg)
            });
            wrapper.remove();
            wrapper = null;

            // 切片保证每张不超过浏览器单边安全尺寸与社交软件预览限制
            const maxPartH = 12000;
            const totalH = fullCanvas.height;
            const parts = Math.max(1, Math.ceil(totalH / maxPartH));
            const partH = Math.ceil(totalH / parts);
            const outputs = [];
            for (let i = 0; i < parts; i++) {
                const sy = i * partH;
                const sh = Math.min(partH, totalH - sy);
                const pc = document.createElement('canvas');
                pc.width = fullCanvas.width;
                pc.height = sh;
                const pctx = pc.getContext('2d');
                pctx.fillStyle = bg;
                pctx.fillRect(0, 0, pc.width, pc.height);
                pctx.drawImage(fullCanvas, 0, sy, fullCanvas.width, sh, 0, 0, fullCanvas.width, sh);
                const blob = await canvasToBlob(pc, fmtVal);
                pc.width = 1; pc.height = 1;
                outputs.push({ filename: parts > 1 ? `整份报告长图_${i + 1}of${parts}.${ext}` : `整份报告长图.${ext}`, blob });
            }
            fullCanvas.width = 1; fullCanvas.height = 1;

            if (outputs.length === 1) {
                saveBlob(outputs[0].blob, outputs[0].filename);
            } else {
                status.textContent = '正在打包长图分段 ZIP…';
                const JSZip = await ensureScript('/static/vendor/jszip.min.js', 'JSZip');
                const zip = new JSZip();
                outputs.forEach(o => zip.file(o.filename, o.blob));
                const zb = await zip.generateAsync({ type: 'blob', compression: 'DEFLATE' });
                saveBlob(zb, `整份报告长图_分${outputs.length}段.zip`);
            }
            status.textContent = `整页长图导出完成（共 ${parts} 段${parts > 1 ? '，已打包 ZIP' : ''}）`;
            toast('整份报告长图已导出');
        } catch (err) {
            if (wrapper) wrapper.remove();
            status.textContent = `长图导出失败：${err.message || err}`;
            toast(`长图导出失败：${err.message || err}`, 'error');
        }
    }

    // ------------------------------------------------------------ 套图下载与复制
    async function renderCardsAtExportScale(onlyIds = null) {
        const data = await resolveReportData();
        return renderCards(data, { ...DEFAULT_OPTIONS, scale: DEFAULT_OPTIONS.scale, only: onlyIds });
    }

    async function renderExportBlobs(ids, onProgress) {
        const data = await resolveReportData();
        const fullCatalog = getCatalog(data, DEFAULT_OPTIONS.catalogMode);
        const wanted = new Set(ids);
        const orderedDefs = fullCatalog.filter(d => wanted.has(d.id));
        const idxMap = new Map(fullCatalog.map((d, i) => [d.id, i]));
        const format = DEFAULT_OPTIONS.format;
        const extName = format === 'jpg' ? 'jpg' : 'png';
        const total = orderedDefs.length;
        let doneCount = 0;
        const bump = () => {
            doneCount += 1;
            if (onProgress) onProgress(Math.min(total, doneCount), total);
        };

        const tasks = [];
        const missingDefs = [];
        const deferreds = new Map();

        orderedDefs.forEach(def => {
            const key = exportBlobCacheKey(def.id, data);
            const filename = `${String((idxMap.get(def.id) ?? 0) + 1).padStart(2, '0')}_${slugFilePart(def.fileSlug || def.name)}.${extName}`;
            let promise;
            if (exportBlobCache.has(key)) {
                promise = exportBlobCache.get(key);
            } else {
                let resolveP, rejectP;
                promise = new Promise((res, rej) => { resolveP = res; rejectP = rej; });
                promise.catch(() => {}); // 防止并发多拒绝时的未处理警告
                exportBlobCache.set(key, promise);
                deferreds.set(def.id, { resolveP, rejectP });
                missingDefs.push(def);
            }
            tasks.push(
                promise.then(blob => ({ id: def.id, title: def.name, filename, blob, def, index: idxMap.get(def.id) || 0 }))
                    .then(item => { bump(); return item; })
            );
        });

        if (missingDefs.length) {
            try {
                await renderCards(data, {
                    ...DEFAULT_OPTIONS,
                    scale: DEFAULT_OPTIONS.scale,
                    format,
                    concurrency: EXPORT_CONCURRENCY,
                    only: missingDefs.map(d => d.id),
                    onCard: (card) => {
                        const d = deferreds.get(card.id);
                        if (!d) return Promise.resolve();
                        // 编码与后续卡片绘制并行；完成后立即释放高清画布显存/内存
                        return encodeCanvasFast(card.canvas, format).then(blob => {
                            card.canvas.width = 1;
                            card.canvas.height = 1;
                            d.resolveP(blob);
                        }, err => d.rejectP(err));
                    }
                });
                // 极端情况下（shouldStop 或漏回调）兜底，防止任务悬挂
                deferreds.forEach(d => d.rejectP(new Error('卡片未生成')));
            } catch (err) {
                deferreds.forEach(d => d.rejectP(err));
            }
        }
        return Promise.all(tasks);
    }

    async function exportCardsInBatches(ids, onBatch) {
        return renderExportBlobs(ids, onBatch);
    }

    function setButtonsBusy(busy) {
        ['ieDownloadZip', 'ieDownloadSeq', 'ieExportLocalBtn', 'ieExportLocalTopBtn'].forEach(id => {
            const btn = document.getElementById(id);
            if (btn) btn.disabled = busy;
        });
    }

    async function buildContactSheetCanvas() {
        const data = await resolveReportData();
        const coreIds = activeCatalog.filter(d => d.isCore !== false).slice(0, 9).map(d => d.id);
        const ids = coreIds.length === 9 ? coreIds : ['cover', 'overview', 'calendar', 'friends', 'rhythm24', 'seasons', 'style', 'words', 'moments'];
        const part = await renderCards(data, { ...DEFAULT_OPTIONS, catalogMode: 'nine', scale: 1, only: ids, concurrency: EXPORT_CONCURRENCY });
        part.sort((a, b) => a.index - b.index);
        const cards = part.map(c => c.canvas);
        if (cards.length !== 9) throw new Error('需要完整的 9 张卡片才能合成九宫格');
        const cell = 1080, pad = 28, gap = 24;
        const total = pad * 2 + cell * 3 + gap * 2;
        const sheet = document.createElement('canvas');
        sheet.width = total;
        sheet.height = total;
        const ctx = sheet.getContext('2d');
        ctx.fillStyle = '#f4f2fb';
        ctx.fillRect(0, 0, total, total);
        cards.forEach((cv, i) => {
            const col = i % 3, row = Math.floor(i / 3);
            const x = pad + col * (cell + gap), y = pad + row * (cell + gap);
            ctx.save();
            ctx.shadowColor = 'rgba(30,20,60,.12)';
            ctx.shadowBlur = 20;
            ctx.shadowOffsetY = 8;
            rr(ctx, x, y, cell, cell, 28);
            ctx.fillStyle = '#ffffff';
            ctx.fill();
            ctx.restore();
            ctx.save();
            rr(ctx, x, y, cell, cell, 28);
            ctx.clip();
            ctx.drawImage(cv, x, y, cell, cell);
            ctx.restore();
            cv.width = 1; cv.height = 1;
        });
        return sheet;
    }

    async function downloadContactSheet() {
        try {
            const st = document.getElementById('ieStatus');
            if (st) st.textContent = '正在生成九图合一总览大图…';
            toast('正在生成九图合一总览大图…');
            const sheet = await buildContactSheetCanvas();
            openSheetPreview(sheet);
            saveBlob(await canvasToBlob(sheet, DEFAULT_OPTIONS.format), `聊天报告_九图合一总览.${DEFAULT_OPTIONS.format === 'jpg' ? 'jpg' : 'png'}`);
            if (st) st.textContent = '已下载「九图合一总览」大图（含全部 9 张核心卡）';
        } catch (err) {
            toast(`总览图生成失败：${err.message || err}`, 'error');
        }
    }

    // 九图合一 / 群年报长图弹层预览：提供下载与关闭
    let sheetOverlayEl = null;
    function openSheetPreview(sheetCanvas, opts = {}) {
        if (!sheetOverlayEl) {
            sheetOverlayEl = document.createElement('div');
            sheetOverlayEl.className = 'ie-lightbox ie-sheet-overlay';
            sheetOverlayEl.hidden = true;
            sheetOverlayEl.innerHTML = `
                <img alt="总览预览">
                <div class="ie-lightbox-bar" style="flex-wrap:wrap">
                    <strong id="ieSheetTitle" style="color:#fff">九图合一总览（一张图看全 9 张卡片）</strong>
                    <button type="button" class="btn btn-sm btn-primary" id="ieSheetDownload"><i class="bi bi-download me-1"></i>下载这张大图</button>
                    <button type="button" class="btn btn-sm btn-light" id="ieSheetClose">关闭</button>
                </div>`;
            document.body.appendChild(sheetOverlayEl);
            sheetOverlayEl.addEventListener('click', async e => {
                if (e.target === sheetOverlayEl || e.target.closest('#ieSheetClose')) { sheetOverlayEl.hidden = true; return; }
                if (e.target.closest('#ieSheetDownload') && sheetOverlayEl._canvas) {
                    const opt = sheetOverlayEl._opts || {};
                    const fmtType = opt.format === 'png' ? 'png' : (opt.format === 'jpg' ? 'jpg' : 'png');
                    const filename = opt.filename || '聊天报告_九图合一总览.png';
                    const btn = e.target.closest('#ieSheetDownload');
                    const oldText = btn.innerHTML;
                    try {
                        btn.disabled = true;
                        btn.textContent = '正在编码大图…';
                        const blob = await encodeCanvasFast(sheetOverlayEl._canvas, fmtType, 0.92);
                        saveBlob(blob, filename.replace(/\.(png|jpg)$/i, `.${fmtType === 'jpg' ? 'jpg' : 'png'}`));
                    } finally {
                        btn.disabled = false;
                        btn.innerHTML = oldText;
                    }
                }
            });
        }
        const fmtType = opts.format === 'jpg' ? 'jpg' : 'png';
        sheetOverlayEl._canvas = sheetCanvas;
        sheetOverlayEl._opts = Object.assign({ format: fmtType, filename: fmtType === 'png' ? '聊天报告_九图合一总览.png' : '群聊年报长图.jpg', title: '九图合一总览（一张图看全 9 张卡片）' }, opts);
        const titleEl = sheetOverlayEl.querySelector('#ieSheetTitle');
        if (titleEl) titleEl.textContent = sheetOverlayEl._opts.title;
        const img = sheetOverlayEl.querySelector('img');
        encodeCanvasFast(sheetCanvas, fmtType, 0.9).then(b => {
            if (sheetOverlayEl._blobUrl) URL.revokeObjectURL(sheetOverlayEl._blobUrl);
            sheetOverlayEl._blobUrl = URL.createObjectURL(b);
            img.src = sheetOverlayEl._blobUrl;
        });
        sheetOverlayEl.hidden = false;
    }

    // 群聊年报图片导出（发群专用：5 张长图，弹窗内预览 + Python 直接写入本地目录）
    let groupPagesOverlayEl = null;
    let groupExportState = { items: [], dir: '', files: [] };

    function blobToDataUrl(blob) {
        return new Promise((resolve, reject) => {
            const fr = new FileReader();
            fr.onload = () => resolve(String(fr.result || ''));
            fr.onerror = () => reject(new Error('图片编码失败'));
            fr.readAsDataURL(blob);
        });
    }

    function openGpxZoom(index) {
        const items = groupExportState.items || [];
        if (!items.length) return;
        if (!groupPagesOverlayEl) {
            groupPagesOverlayEl = document.createElement('div');
            groupPagesOverlayEl.className = 'gpx-overlay';
            groupPagesOverlayEl.hidden = true;
            document.body.appendChild(groupPagesOverlayEl);
            groupPagesOverlayEl.addEventListener('click', (e) => {
                if (e.target === groupPagesOverlayEl || e.target.closest('[data-gpx-close]')) { closeGpxZoom(); return; }
                if (e.target.closest('[data-gpx-prev]')) { stepGpxZoom(-1); return; }
                if (e.target.closest('[data-gpx-next]')) { stepGpxZoom(1); return; }
            });
            document.addEventListener('keydown', (e) => {
                if (!groupPagesOverlayEl || groupPagesOverlayEl.hidden) return;
                if (e.key === 'Escape') { closeGpxZoom(); return; }
                if (e.key === 'ArrowLeft') { stepGpxZoom(-1); return; }
                if (e.key === 'ArrowRight') { stepGpxZoom(1); return; }
            });
        }
        groupPagesOverlayEl._index = Math.max(0, Math.min(items.length - 1, Number(index) || 0));
        renderGpxZoom();
        groupPagesOverlayEl.hidden = false;
    }

    function stepGpxZoom(delta) {
        if (!groupPagesOverlayEl || groupPagesOverlayEl.hidden) return;
        const items = groupExportState.items || [];
        if (!items.length) return;
        groupPagesOverlayEl._index = (groupPagesOverlayEl._index + delta + items.length) % items.length;
        renderGpxZoom();
    }

    function renderGpxZoom() {
        if (!groupPagesOverlayEl) return;
        const items = groupExportState.items || [];
        const i = groupPagesOverlayEl._index || 0;
        const it = items[i];
        if (!it) return;
        groupPagesOverlayEl.innerHTML = `
            <div class="gpx-zoom-panel">
                <div class="gpx-head">
                    <div><strong>第 ${i + 1} / ${items.length} 张 · ${escapeHtml(it.filename)}</strong><small>${it.w}×${it.h}px · 已保存到本地目录</small></div>
                    <div class="gpx-head-btns">
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-gpx-prev="1"><i class="bi bi-chevron-left me-1"></i>上一张</button>
                        <button type="button" class="btn btn-sm btn-outline-secondary" data-gpx-next="1">下一张<i class="bi bi-chevron-right ms-1"></i></button>
                        <button type="button" class="btn btn-sm btn-light" data-gpx-close="1">关闭</button>
                    </div>
                </div>
                <div class="gpx-zoom-body"><img src="${it.url}" alt="第 ${i + 1} 张"></div>
            </div>`;
    }

    function closeGpxZoom() {
        if (groupPagesOverlayEl) groupPagesOverlayEl.hidden = true;
    }

    function renderGroupExportResult(opts = {}) {
        const area = document.getElementById('gpxResultArea');
        const plan = document.getElementById('gpxPlanArea');
        const grid = document.getElementById('ieCardGrid');
        if (!area) return;
        const items = groupExportState.items || [];
        const dir = groupExportState.dir || '';
        if (!items.length) {
            area.hidden = true;
            area.innerHTML = '';
            if (plan) plan.hidden = false;
            if (grid) grid.hidden = false;
            return;
        }
        if (plan) plan.hidden = true;
        if (grid) grid.hidden = true;
        area.hidden = false;
        const isPersonalResult = Boolean(opts.personal);
        area.innerHTML = `
            <div class="gpx-result-bar">
                <div style="min-width:0">
                    <strong style="display:block;font-size:13.5px">已保存 ${items.length} 张图片到本地目录</strong>
                    <code class="gpx-path">${escapeHtml(dir)}</code>
                </div>
                <div class="d-flex gap-2 flex-wrap">
                    ${isPersonalResult ? '<button type="button" class="btn btn-sm btn-outline-secondary" data-gpx-back-cards="1"><i class="bi bi-arrow-left me-1"></i>返回卡片选择</button>' : ''}
                    <button type="button" class="btn btn-sm btn-primary" data-gpx-open-folder="1"><i class="bi bi-folder2-open me-1"></i>打开文件夹</button>
                </div>
            </div>
            <div class="gpx-grid-inline" style="${isPersonalResult ? 'grid-template-columns:repeat(3,minmax(0,1fr));max-height:62vh;overflow-y:auto;padding-right:4px' : ''}">
                ${items.map((it, i) => `
                    <div class="gpx-thumb" data-gpx-zoom="${i}" title="点击放大预览">
                        <img src="${it.url}" alt="${escapeHtml(it.label || ('第 ' + (i + 1) + ' 张'))}">
                        <div class="gpx-thumb-cap"><span>${escapeHtml(it.label || ('第 ' + (i + 1) + ' 张'))} · ${it.w}×${it.h}px</span><span><i class="bi bi-arrows-fullscreen"></i></span></div>
                    </div>`).join('')}
            </div>`;
    }

    function clearSavedExportPreview() {
        (groupExportState.items || []).forEach(it => { try { URL.revokeObjectURL(it.url); } catch (_) {} });
        groupExportState = { items: [], dir: '', files: [] };
        renderGroupExportResult();
    }

    async function openExportFolder() {
        const dir = groupExportState.dir;
        if (!dir) { toast('请先生成并保存图片到本地目录', 'warning'); return; }
        try {
            const resp = await fetch('/api/group/report/open-export-folder', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ dir })
            });
            const json = await resp.json();
            if (!resp.ok || json.status === 'error') throw new Error(json.message || '打开文件夹失败');
        } catch (err) {
            toast(`打开文件夹失败：${err.message || err}`, 'error');
        }
    }

    async function exportGroupPages(autoSave = true) {
        const data = currentReportCache || await resolveReportData();
        if (!isGroupReportData(data)) {
            toast('请先打开一份「群聊年度报告」再导出群年报图片', 'warning');
            return;
        }
        const ge = getGroupExt();
        if (!ge || typeof ge.renderPages !== 'function') {
            toast('群聊导出模块未加载，请刷新页面重试', 'error');
            return;
        }
        const st = document.getElementById('ieStatus');
        const btn = document.getElementById('ieGroupPagesBtn');
        const jpgBox = document.getElementById('ieLongPosterJpg');
        const format = jpgBox ? (jpgBox.checked ? 'jpg' : 'png') : 'jpg';
        const ext = format === 'jpg' ? 'jpg' : 'png';
        const labels = ['封面与核心数据', '群友荣耀榜上', '群友荣耀榜下与每月话事人', '时间节奏与热力日历高光', '群聊词云与潜水围观团'];
        try {
            if (btn) btn.disabled = true;
            if (st) st.textContent = '正在绘制 5 张群年报长图（加载群友头像、曲线与词云）…';
            toast('正在生成 5 张群年报长图…');
            const meta = buildMeta(data, DEFAULT_OPTIONS);
            const T = THEMES[DEFAULT_OPTIONS.theme] || THEMES.lavender;
            const pages = await ge.renderPages(data, T, meta);
            const safeName = DEFAULT_OPTIONS.privacy === 'mask' ? '群聊' : slugFilePart((data.group_info?.name || '群聊').slice(0, 24));
            (groupExportState.items || []).forEach(it => { try { URL.revokeObjectURL(it.url); } catch (_) {} });
            const items = [];
            const payloadFiles = [];
            for (let i = 0; i < pages.length; i++) {
                if (st) st.textContent = `正在编码第 ${i + 1}/${pages.length} 张…`;
                await new Promise(r => setTimeout(r, 0));
                const blob = await encodeCanvasFast(pages[i], format, 0.92);
                const filename = `${String(i + 1).padStart(2, '0')}_${labels[i] || '长图'}.${ext}`;
                items.push({ blob, filename, w: pages[i].width, h: pages[i].height, url: URL.createObjectURL(blob) });
                payloadFiles.push({ filename, data: await blobToDataUrl(blob) });
            }
            if (st) st.textContent = '正在写入本地导出目录…';
            const resp = await fetch('/api/group/report/export-images', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    group_name: safeName,
                    start_date: meta.startStr,
                    end_date: meta.endStr,
                    files: payloadFiles
                })
            });
            const json = await resp.json();
            if (!resp.ok || json.status === 'error') throw new Error(json.message || '写入本地目录失败');
            groupExportState = { items, dir: json.dir || '', files: json.files || [] };
            renderGroupExportResult();
            if (st) st.textContent = `已生成 ${items.length} 张长图并保存到：${json.dir || ''}`;
            toast(`已生成 ${items.length} 张群年报长图，并保存到本地导出目录`);
        } catch (err) {
            console.error('[ReportExport] 群年报图片失败', err);
            if (st) st.textContent = `群年报图片失败：${err.message || err}`;
            toast(`群年报图片生成失败：${err.message || err}`, 'error');
        } finally {
            if (btn) btn.disabled = false;
        }
    }

    async function exportGroupLongPoster(autoSave = true) {
        return exportGroupPages(autoSave);
    }

    // 个人/双人报告：勾选的卡片直接写入本地 导出图片/个人年报/<昵称>_<起>_<止>/（分批上传防大包超时）
    async function exportPersonalToLocal() {
        const data = currentReportCache || await resolveReportData();
        if (isGroupReportData(data)) { await exportGroupPages(true); return; }
        const ids = activeCatalog.filter(d => DEFAULT_OPTIONS.selected.has(d.id)).map(d => d.id);
        if (!ids.length) { toast('请至少勾选一张要导出的卡片', 'warning'); return; }
        const st = document.getElementById('ieStatus');
        setButtonsBusy(true);
        try {
            toast(`正在准备 ${ids.length} 张卡片并保存到本地文件夹…`);
            const items = await exportCardsInBatches(ids, (done, total) => {
                if (st) st.textContent = `正在绘制与编码图片 ${done}/${total}…`;
            });
            const meta = buildMeta(data, DEFAULT_OPTIONS);
            const scale = Number(DEFAULT_OPTIONS.scale || 1);
            const w = 1080 * scale, h = (DEFAULT_OPTIONS.ratio === '3:4' ? 1440 : 1080) * scale;
            const u1Name = data.participants?.user1?.name || data.participants?.user1?.nickname || '';
            const u2Name = data.participants?.user2?.name || data.participants?.user2?.nickname || '';
            const ownerLabel = (data.report_type === 'duo' || u1Name || u2Name)
                ? (DEFAULT_OPTIONS.privacy === 'mask' ? '双人报告' : `双人报告_${slugFilePart(u1Name || 'A')}_${slugFilePart(u2Name || 'B')}`)
                : '我的聊天年报';

            let dir = '', folderName = '', allPaths = [];
            const outItems = [];
            const BATCH = 4;
            for (let start = 0; start < items.length; start += BATCH) {
                const slice = items.slice(start, start + BATCH);
                if (st) st.textContent = `正在写入本地目录 ${Math.min(start + slice.length, items.length)}/${items.length}…`;
                await new Promise(r => setTimeout(r, 0));
                const payloadFiles = [];
                for (let j = 0; j < slice.length; j++) {
                    const it = slice[j];
                    const seq = start + j + 1;
                    const cleanBase = String(it.filename || 'card.jpg').replace(/^\d+_/, '');
                    const filename = `${String(seq).padStart(2, '0')}_${cleanBase}`;
                    payloadFiles.push({ filename, data: await blobToDataUrl(it.blob) });
                    outItems.push({ blob: it.blob, filename, w, h, url: URL.createObjectURL(it.blob), label: `${String(seq).padStart(2, '0')} ${String(it.title || '').replace(/ · .*/, '')}` });
                }
                const resp = await fetch('/api/personal/report/export-images', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        owner_label: ownerLabel,
                        start_date: meta.startStr,
                        end_date: meta.endStr,
                        folder_name: folderName || undefined,
                        clean: start === 0,
                        files: payloadFiles
                    })
                });
                const json = await resp.json();
                if (!resp.ok || json.status === 'error') throw new Error(json.message || '写入本地目录失败');
                dir = json.dir || dir;
                folderName = json.folder_name || folderName;
                allPaths = allPaths.concat(json.files || []);
            }
            clearSavedExportPreview();
            groupExportState = { items: outItems, dir, files: allPaths };
            renderGroupExportResult({ personal: true });
            if (st) st.textContent = `已保存 ${outItems.length} 张图片到：${dir}`;
            toast(`已保存 ${outItems.length} 张图片到本地文件夹`);
        } catch (err) {
            console.error('[ReportExport] 个人年报本地导出失败', err);
            if (st) st.textContent = `本地导出失败：${err.message || err}`;
            toast(`本地导出失败：${err.message || err}`, 'error');
        } finally {
            setButtonsBusy(false);
        }
    }

    async function openLongPoster() {
        await open();
        await exportGroupPages(false);
    }

    async function downloadZip() {
        const ids = activeCatalog.filter(d => DEFAULT_OPTIONS.selected.has(d.id)).map(d => d.id);
        if (!ids.length) { toast('请至少勾选一张卡片', 'warning'); return; }
        setButtonsBusy(true);
        const status = document.getElementById('ieStatus');
        try {
            const items = await exportCardsInBatches(ids, (done, total) => {
                if (status) status.textContent = `正在并发绘制与编码高清卡片 ${done}/${total}…`;
            });
            if (status) status.textContent = '正在打包 ZIP…';
            const JSZip = await ensureScript('/static/vendor/jszip.min.js', 'JSZip');
            const zip = new JSZip();
            items.forEach((c, idx) => {
                const baseName = c.filename.replace(/^\d+_/, '');
                zip.file(`${String(idx + 1).padStart(2, '0')}_${baseName}`, c.blob);
            });
            // PNG/JPG 本身已是压缩格式，STORE 直接归档可避免重复 DEFLATE 压缩浪费数秒 CPU
            let lastPct = -1;
            const zipBlob = await zip.generateAsync({ type: 'blob', compression: 'STORE' }, meta => {
                const pct = Math.round(meta.percent || 0);
                if (pct !== lastPct && status) { lastPct = pct; status.textContent = `正在打包 ZIP… ${pct}%`; }
            });
            const themeName = (THEMES[DEFAULT_OPTIONS.theme] || THEMES.lavender).name;
            const modeName = DEFAULT_OPTIONS.catalogMode === 'nine' ? '精选九图' : '完整全维度套图';
            const zipPrefix = isGroupReportData(currentReportCache)
                ? (currentReportCache.group_info?.is_merged ? '群聊合并年报' : '群聊年报')
                : '聊天报告';
            saveBlob(zipBlob, `${zipPrefix}_${modeName}_${themeName}_${items.length}张.zip`);
            status.textContent = `已打包下载 ${items.length} 张高清图片（ZIP）`;
            toast(`已开始下载 ${items.length} 张图片的 ZIP 压缩包`);
        } catch (err) {
            if (status) status.textContent = `导出失败：${err.message || err}`;
            toast(`导出失败：${err.message || err}`, 'error');
        } finally {
            setButtonsBusy(false);
        }
    }

    async function downloadSeq() {
        const ids = activeCatalog.filter(d => DEFAULT_OPTIONS.selected.has(d.id)).map(d => d.id);
        if (!ids.length) { toast('请至少勾选一张卡片', 'warning'); return; }
        setButtonsBusy(true);
        const status = document.getElementById('ieStatus');
        try {
            // 先并发把全部高清图绘制并编码完成，再依次触发浏览器下载
            const items = await renderExportBlobs(ids, (done, total) => {
                if (status) status.textContent = `正在并发准备图片 ${done}/${total}…`;
            });
            for (let i = 0; i < items.length; i++) {
                saveBlob(items[i].blob, items[i].filename);
                if (status) status.textContent = `正在触发下载第 ${i + 1}/${items.length} 张…（浏览器可能提示允许多文件下载）`;
                if (i < items.length - 1) await new Promise(r => setTimeout(r, 220));
            }
            toast(`已依次触发 ${items.length} 张图片下载`);
            if (status) status.textContent = `已触发 ${items.length} 张下载`;
        } catch (err) {
            toast(`下载失败：${err.message || err}`, 'error');
        } finally {
            setButtonsBusy(false);
        }
    }

    async function downloadSingle(indexOrId) {
        const def = typeof indexOrId === 'string' ? activeCatalog.find(d => d.id === indexOrId) : activeCatalog[indexOrId];
        if (!def) return;
        try {
            toast('正在生成高清图片…');
            const items = await renderExportBlobs([def.id]);
            const it = items[0];
            if (it && it.blob) {
                saveBlob(it.blob, it.filename);
                toast(`已下载：${it.title || it.def?.name || def.name}`);
            }
        } catch (err) {
            toast(`下载失败：${err.message || err}`, 'error');
        }
    }

    async function copySingle(index) {
        const def = activeCatalog[index];
        if (!def) return;
        try {
            let blob = null;
            if (DEFAULT_OPTIONS.format === 'png') {
                const items = await renderExportBlobs([def.id]);
                blob = items[0]?.blob || null;
            } else {
                const cards = await renderCardsAtExportScale([def.id]);
                const c = cards[0];
                if (c) {
                    blob = await canvasToBlob(c.canvas, 'png');
                    c.canvas.width = 1; c.canvas.height = 1;
                }
            }
            if (!blob) return;
            if (!navigator.clipboard || typeof ClipboardItem === 'undefined') throw new Error('当前浏览器不支持复制图片');
            await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
            toast('已复制图片到剪贴板，可直接粘贴发送');
        } catch (err) {
            toast(`复制失败：${err.message || err}（可改用下载）`, 'error');
        }
    }

    async function openLightbox(index) {
        const def = activeCatalog[index];
        if (!def) return;
        const status = document.getElementById('ieStatus');
        lightboxState.index = index;
        lightboxEl.hidden = false;
        const imgEl = lightboxEl.querySelector('img');
        imgEl.style.opacity = '0.35';
        document.getElementById('ieLightboxTitle').textContent = `${String(index + 1).padStart(2, '0')} · ${def.name}（共 ${activeCatalog.length} 张）`;
        if (status) status.textContent = '正在加载大图…';
        try {
            const data = await resolveReportData();
            const scale = DEFAULT_OPTIONS.scale === 2 ? 1.5 : DEFAULT_OPTIONS.scale;
            const lbKey = `${exportBlobCacheKey(def.id, data)}|lb${scale}`;
            const applyUrl = (url) => {
                if (lightboxState.index !== index || lightboxEl.hidden) return;
                lightboxState.url = url;
                imgEl.onload = () => { imgEl.style.opacity = '1'; };
                imgEl.src = url;
                if (status) status.textContent = '预览已就绪';
            };
            const hit = lightboxCache.get(lbKey);
            if (hit) { applyUrl(hit.url); return; }

            const all = await renderCards(data, { ...DEFAULT_OPTIONS, scale, only: [def.id], concurrency: 2 });
            const c = all[0];
            if (!c) return;
            const url = URL.createObjectURL(await canvasToBlob(c.canvas, 'png'));
            c.canvas.width = 1; c.canvas.height = 1;
            lightboxCache.set(lbKey, { url });
            if (lightboxCache.size > 30) {
                const oldestKey = lightboxCache.keys().next().value;
                const oldest = lightboxCache.get(oldestKey);
                lightboxCache.delete(oldestKey);
                if (oldest?.url && oldest.url !== lightboxState.url) setTimeout(() => URL.revokeObjectURL(oldest.url), 2000);
            }
            applyUrl(url);
        } catch (err) {
            if (status) status.textContent = `大图加载失败：${err.message || err}`;
        }
    }

    function stepLightbox(delta) {
        if (!activeCatalog.length || lightboxState.index < 0) return;
        const next = (lightboxState.index + delta + activeCatalog.length) % activeCatalog.length;
        openLightbox(next);
    }

    function closeLightbox() {
        if (!lightboxEl) return;
        lightboxEl.hidden = true;
        lightboxState.index = -1;
    }

    function onModalClick(e) {
        if (e.target.closest('[data-ie-close]')) { close(); return; }
        if (e.target.closest('[data-ie-switch-blocks]')) { switchTab('blocks'); return; }
        const tab = e.target.closest('[data-ie-tab]');
        if (tab) { switchTab(tab.dataset.ieTab); return; }

        const tgBtn = e.target.closest('[data-ie-tgroup]');
        if (tgBtn) {
            currentThemeGroup = tgBtn.dataset.ieTgroup || 'light';
            // 仅局部刷新主题选择器，保留右侧所有预览卡片与进度
            const box = document.getElementById('ieThemePickerBox');
            if (box) {
                const lightThemes = Object.values(THEMES).filter(t => !t.dark);
                const darkThemes = Object.values(THEMES).filter(t => t.dark);
                const list = currentThemeGroup === 'light' ? lightThemes : darkThemes;
                box.innerHTML = `
                    <div class="ie-theme-filter">
                        <button type="button" class="${currentThemeGroup === 'light' ? 'active' : ''}" data-ie-tgroup="light">浅色（${lightThemes.length}）</button>
                        <button type="button" class="${currentThemeGroup === 'dark' ? 'active' : ''}" data-ie-tgroup="dark">深色（${darkThemes.length}）</button>
                    </div>
                    <div class="ie-theme-grid">${list.map(t => `
                        <button type="button" class="ie-theme-btn ${DEFAULT_OPTIONS.theme === t.key ? 'active' : ''}" data-ie-theme="${t.key}" title="${t.name}">
                            <div class="ie-theme-swatch" style="background:${t.swatch}"></div>
                            <span class="ie-theme-name">${t.name}<em class="ie-theme-tag">${t.dark ? '深' : '浅'}</em></span>
                        </button>`).join('')}</div>`;
            }
            return;
        }

        const themeBtn = e.target.closest('[data-ie-theme]');
        if (themeBtn) {
            DEFAULT_OPTIONS.theme = themeBtn.dataset.ieTheme;
            modalEl.querySelectorAll('[data-ie-theme]').forEach(b => b.classList.toggle('active', b === themeBtn));
            schedulePreview();
            return;
        }
        const segBtn = e.target.closest('.ie-seg[data-ie-seg] button');
        if (segBtn) {
            const key = segBtn.parentElement.dataset.ieSeg;
            const val = key === 'scale' ? Number(segBtn.dataset.val) : segBtn.dataset.val;
            DEFAULT_OPTIONS[key] = val;
            if (key === 'catalogMode') {
                // 切换套图范围时默认全选新目录
                DEFAULT_OPTIONS.selected.clear();
                syncActiveCatalog(currentReportCache || window.__CURRENT_REPORT_DATA__).forEach(d => DEFAULT_OPTIONS.selected.add(d.id));
                renderNineSettings();
                clearSavedExportPreview();
                renderNineSkeleton();
                refreshCheckUi();
                refreshPreviews();
            } else {
                segBtn.parentElement.querySelectorAll('button').forEach(b => b.classList.toggle('active', b === segBtn));
                if (key === 'ratio' || key === 'nameMode') schedulePreview();
                else if (key === 'scale' || key === 'format') {
                    const st = document.getElementById('ieStatus');
                    if (st) st.textContent = `导出设置已更新：${DEFAULT_OPTIONS.scale === 2 ? '超清 2160px' : '标准 1080px'} · ${DEFAULT_OPTIONS.format.toUpperCase()}`;
                }
            }
            return;
        }
        if (e.target.closest('#ieDownloadZip') || e.target.closest('[data-ie-zip-now]')) { downloadZip(); return; }
        if (e.target.closest('#ieExportLocalBtn') || e.target.closest('#ieExportLocalTopBtn')) { exportPersonalToLocal(); return; }
        if (e.target.closest('#ieGroupPagesBtn') || e.target.closest('#ieGroupLongPosterBtn')) { exportGroupPages(true); return; }
        if (e.target.closest('[data-gpx-open-folder]')) { openExportFolder(); return; }
        if (e.target.closest('[data-gpx-back-cards]')) { clearSavedExportPreview(); return; }
        const gpxThumb = e.target.closest('[data-gpx-zoom]');
        if (gpxThumb) { openGpxZoom(Number(gpxThumb.dataset.gpxZoom)); return; }
        if (e.target.closest('#ieSheetBtn')) { downloadContactSheet(); return; }
        if (e.target.closest('#ieDownloadSeq')) { downloadSeq(); return; }
        if (e.target.closest('#ieSelectAll')) { activeCatalog.forEach(d => DEFAULT_OPTIONS.selected.add(d.id)); refreshCheckUi(); return; }
        if (e.target.closest('#ieSelectNone')) { DEFAULT_OPTIONS.selected.clear(); refreshCheckUi(); return; }
        if (e.target.closest('#ieCoreOnly')) {
            DEFAULT_OPTIONS.selected.clear();
            activeCatalog.filter(d => d.isCore !== false).forEach(d => DEFAULT_OPTIONS.selected.add(d.id));
            refreshCheckUi();
            return;
        }
        if (e.target.closest('#ieWaterOnly')) { applyWaterOnlySelection(); return; }

        const singleBtn = e.target.closest('[data-ie-single]');
        if (singleBtn) { e.stopPropagation(); downloadSingle(Number(singleBtn.dataset.ieSingle)); return; }
        const copyBtn = e.target.closest('[data-ie-copy]');
        if (copyBtn) { e.stopPropagation(); copySingle(Number(copyBtn.dataset.ieCopy)); return; }
        const zoomBtn = e.target.closest('[data-ie-zoom]');
        if (zoomBtn) { openLightbox(Number(zoomBtn.dataset.ieZoom)); return; }
    }

    function onModalChange(e) {
        const sel = e.target.closest('[data-ie-check]');
        if (sel) {
            const id = sel.dataset.ieCheck;
            if (sel.checked) DEFAULT_OPTIONS.selected.add(id);
            else DEFAULT_OPTIONS.selected.delete(id);
            refreshCheckUi();
            return;
        }
        if (e.target.closest('[data-ie-block]')) {
            const key = String(e.target.value);
            if (e.target.checked) blockSelection.add(key); else blockSelection.delete(key);
            return;
        }
        if (e.target.id === 'iePrivacy') {
            DEFAULT_OPTIONS.privacy = e.target.value;
            schedulePreview();
        }
    }

    function onModalInput(e) {
        if (e.target.id === 'ieTitle' || e.target.id === 'ieSignature') {
            DEFAULT_OPTIONS[e.target.id === 'ieTitle' ? 'title' : 'signature'] = e.target.value;
            schedulePreview();
        }
    }

    function switchTab(tab) {
        activeTab = tab;
        modalEl.querySelectorAll('[data-ie-tab]').forEach(b => b.classList.toggle('active', b.dataset.ieTab === tab));
        document.getElementById('iePaneNine').hidden = tab !== 'nine';
        document.getElementById('iePaneBlocks').hidden = tab !== 'blocks';
        if (tab === 'blocks') renderBlocksTab();
    }

    async function open() {
        ensureModal();
        modalEl.hidden = false;
        document.body.classList.add('img-export-open');
        try {
            currentReportCache = await resolveReportData();
            const groupMode = isGroupReportData(currentReportCache);
            const tabsEl = modalEl.querySelector('.img-export-tabs');
            if (tabsEl) tabsEl.style.display = groupMode ? 'none' : '';
            const headP = modalEl.querySelector('.img-export-head p');
            if (headP) headP.textContent = groupMode
                ? '群聊年度报告专用：一键生成 5 张包含全部内容的长图，适合直接发回群里'
                : '浅色精美套图、全维度完整图集、双人专属卡片，以及原报告区块与整页长图导出';
            if (groupMode) {
                const curTheme = THEMES[DEFAULT_OPTIONS.theme];
                if (curTheme && currentThemeGroup !== (curTheme.dark ? 'dark' : 'light')) {
                    currentThemeGroup = curTheme.dark ? 'dark' : 'light';
                }
                groupExportState = { items: [], dir: '', files: [] };
                renderNineSettings();
                const st = document.getElementById('ieStatus');
                if (st) st.textContent = '点击左侧按钮生成 5 张群年报长图（约 5~10 秒）';
                return;
            }
            const sigGroupIds = currentReportCache.group_info
                ? (currentReportCache.group_info.user_ids || [currentReportCache.group_info.user_id || '']).join(',')
                : '';
            const signature = `${currentReportCache.period?.start_date}|${currentReportCache.period?.end_date}|${currentReportCache.report_type || ''}|${sigGroupIds}`;
            const needInitSelection = DEFAULT_OPTIONS.selected.size === 0 || open._lastSignature !== signature;
            syncActiveCatalog(currentReportCache);
            if (needInitSelection) {
                DEFAULT_OPTIONS.selected.clear();
                activeCatalog.forEach(d => DEFAULT_OPTIONS.selected.add(d.id));
                open._lastSignature = signature;
            }
            // 如果当前主题属于另一组，自动把主题选择面板切到对应分组
            const curTheme = THEMES[DEFAULT_OPTIONS.theme];
            if (curTheme && currentThemeGroup !== (curTheme.dark ? 'dark' : 'light')) {
                currentThemeGroup = curTheme.dark ? 'dark' : 'light';
            }
            clearSavedExportPreview();
            renderNineSettings();
            if (catalogSignature(activeCatalog) !== skeletonSignature || !document.getElementById('ieCardGrid')?.children.length) {
                renderNineSkeleton();
            }
            refreshCheckUi();
        } catch (err) {
            toast(err.message || String(err), 'error');
        }
        if (open._preset === 'water') {
            open._preset = null;
            applyWaterOnlySelection();
            return;
        }
        refreshPreviews();
    }

    function applyWaterOnlySelection() {
        const data = currentReportCache || window.__CURRENT_REPORT_DATA__ || {};
        if (!data.group_analysis) {
            toast('当前报告还没有水群统计数据，请先重新生成一次报告', 'error');
            return;
        }
        DEFAULT_OPTIONS.catalogMode = 'full';
        const cat = syncActiveCatalog(data);
        DEFAULT_OPTIONS.selected.clear();
        cat.filter(d => d.id === 'groupWater' || d.id === 'groupLurk').forEach(d => DEFAULT_OPTIONS.selected.add(d.id));
        renderNineSettings();
        refreshCheckUi();
        refreshPreviews();
    }

    async function openWater() {
        open._preset = 'water';
        return open();
    }

    function close() {
        if (!modalEl) return;
        modalEl.hidden = true;
        document.body.classList.remove('img-export-open');
        closeLightbox();
        if (sheetOverlayEl) sheetOverlayEl.hidden = true;
        clearTimeout(previewTimer);
        previewToken++;
    }

    function mountFab() {
        if (!document.getElementById('reportViewContent')) return;
        if (document.getElementById('imgExportFab')) return;
        const cur = window.__CURRENT_REPORT_DATA__ || {};
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.id = 'imgExportFab';
        btn.className = 'img-export-fab';
        btn.innerHTML = isGroupReportData(cur) ? '<i class="bi bi-images"></i>导出群年报 · 5 张长图' : '<i class="bi bi-image-fill"></i>导出图片 · 九图 / 全集';
        btn.addEventListener('click', open);
        document.body.appendChild(btn);
    }

    window.ReportExporter = {
        buildPieEntries, normalizeTypes, typeColor, TYPE_PALETTE,
        open, openWater, openLongPoster, exportGroupLongPoster, exportGroupPages, exportPersonalToLocal, close, renderCards, getCatalog, THEMES, CARD_DEFS,
        discoverBlocks, getGroupExt, buildMeta, captureBlockElement, currentBlockBg, encodeCanvasFast, downloadZip, downloadSingle, exportLongImage, scopeNoteForCard
    };

    function boot() {
        if (document.body.classList.contains('embedded-report')) return;
        mountFab();
        const topBtn = document.getElementById('exportImagesBtn');
        if (topBtn) {
            topBtn.addEventListener('click', open);
            if (isGroupReportData(window.__CURRENT_REPORT_DATA__ || {})) {
                topBtn.innerHTML = '<i class="bi bi-images me-1"></i>导出群年报图片 · 5 张长图';
            }
        }
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
})();
