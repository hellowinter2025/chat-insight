// Embedded documents expose only report rendering primitives. WPF owns all dialogs and file I/O.
(() => {
    const engine = window.ReportExporter;
    const data = () => window.__CURRENT_REPORT_DATA__;
    const blocks = () => engine.discoverBlocks(document.querySelector('.report-rendered'), true);
    const cards = mode => engine.getCatalog(data(), mode)
        .map(({id, name, kind, isCore}) => ({id, name, kind: kind || '', isCore: isCore !== false}));
    const jobs = new Map();
    let pages, previewJob = null;

    function catalog() {
        return {
            group: data().report_type === 'group',
            themes: Object.values(engine.THEMES).map(({key, name}) => ({key, name})),
            nine: cards('nine'), full: cards('full'),
            blocks: blocks().map(({key, label, kind}) => ({id:key, name:label, kind}))
        };
    }

    function toBase64(blob) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onerror = () => reject(Error('读取图片失败'));
            reader.onload = () => resolve(String(reader.result || '').split(',')[1] || '');
            reader.readAsDataURL(blob);
        });
    }

    async function render(o) {
        await document.fonts.ready;
        const report = data();
        const args = {...o, strict:true, catalogMode: o.mode === 'full' ? 'full' : 'nine'};
        let canvas;
        if (o.mode === 'blocks' || o.mode === 'long') {
            const el = o.mode === 'blocks' ? blocks().find(x => x.key === o.id)?.el : document.querySelector('.report-rendered');
            if (!el) throw Error('报告区块不存在');
            // Capture the original rendered canvas elements. cloneNode loses their pixels.
            const scale = Math.min(o.scale, 30000 / Math.max(el.scrollHeight,1),
                Math.sqrt(80000000 / Math.max(1,el.scrollHeight*el.scrollWidth)));
            return engine.captureBlockElement(el, scale, engine.currentBlockBg(), o.format);
        }
        if (o.mode === 'pages' || o.mode === 'poster') {
            const ge = engine.getGroupExt();
            const theme = engine.THEMES[o.theme];
            const meta = engine.buildMeta(report, args);
            if (o.mode === 'poster') canvas = await ge.renderLongPoster(report, theme, meta);
            else {
                const key = JSON.stringify({...o, id: null});
                if (!pages || key !== pages.key)
                    pages = {key, items:await ge.renderPages(report, theme, meta)};
                canvas = pages.items[Number(o.id)];
            }
        } else if (o.mode === 'sheet') {
            const items = await engine.renderCards(report, {...args, scale:1, ratio:'1:1'});
            if (items.length !== 9) throw Error('需要完整的九张卡片');
            canvas = document.createElement('canvas');
            canvas.width = canvas.height = 3344;
            const ctx = canvas.getContext('2d');
            ctx.fillStyle = '#f4f2fb';
            ctx.fillRect(0,0,3344,3344);
            items.forEach(({canvas:card}, i) => {
                ctx.drawImage(card, 28+(i%3)*1104, 28+Math.floor(i/3)*1104);
                card.width = card.height = 1;
            });
        } else {
            const items = await engine.renderCards(report, {...args, only:[o.id]});
            canvas = items[0]?.canvas;
        }
        if (!canvas?.width) throw Error('未生成图片');
        return engine.encodeCanvasFast(canvas, o.format, 0.94);
    }

    function start(options, id = 'default') {
        const current = {state:'busy'};
        jobs.set(id, current);
        render(options).then(toBase64).then(result => {
            current.data = result;
            current.state = 'ready';
        }).catch(e => {current.state = 'error'; current.error = String(e);});
        return true;
    }

    // 卡片模式批量缩略图预览：复用网页导出引擎的共享头像预载与并行编码，逐张入队。
    async function runPreview(o) {
        const job = previewJob = {state: 'busy', error: '', total: 0, done: 0, items: {}, errors: {}};
        try {
            await document.fonts.ready;
            const report = data();
            const args = {
                ...o, strict: false, format: 'png',
                catalogMode: o.mode === 'full' ? 'full' : 'nine'
            };
            const catalogAll = engine.getCatalog(report, args.catalogMode);
            const only = Array.isArray(args.only) && args.only.length ? new Set(args.only) : null;
            job.total = catalogAll.filter(d => !only || only.has(d.id)).length;
            await engine.renderCards(report, {
                ...args,
                only: args.only,
                concurrency: o.concurrency || 8,
                shouldStop: () => job !== previewJob,
                onCard: async card => {
                    if (job !== previewJob) return;
                    try {
                        const blob = await engine.encodeCanvasFast(card.canvas, 'png', 0.9);
                        if (job !== previewJob) return;
                        job.items[card.id] = await toBase64(blob);
                    } catch (e) {
                        if (job === previewJob) job.errors[card.id] = String(e?.message || e);
                    } finally {
                        if (job === previewJob) job.done += 1;
                        card.canvas.width = card.canvas.height = 1;
                    }
                }
            });
            if (job !== previewJob) return;
            job.state = 'ready';
        } catch (e) {
            if (job === previewJob) { job.state = 'error'; job.error = String(e?.message || e); }
        }
    }

    window.desktopRender = {
        catalog, start,
        status: (id = 'default') => {
            const j = jobs.get(id) || {};
            return {state: j.state || 'idle', error: j.error, length: j.data?.length || 0};
        },
        chunk: (offset, id = 'default') => jobs.get(id)?.data?.slice(offset, offset + 524288) || '',
        drop: (id = 'default') => { jobs.delete(id); return true; },
        preview: {
            start: o => { runPreview(o); return true; },
            status: () => previewJob
                ? {state: previewJob.state, error: previewJob.error, total: previewJob.total, done: previewJob.done}
                : {state: 'idle', total: 0, done: 0},
            readyIds: () => Object.keys(previewJob?.items || {}),
            take: id => {
                const p = previewJob;
                if (!p || !(id in p.items)) return '';
                const v = p.items[id];
                delete p.items[id];
                return v;
            },
            cancel: () => { previewJob = null; return true; }
        },
        release: () => { jobs.clear(); pages = null; previewJob = null; },
        async prepare() {
            await document.fonts.ready;
            await Promise.allSettled([...document.images].map(img => img.decode()));
            for (const chart of Object.values(Chart.instances)) chart.update('none');
            this.ready = true;
        }
    };
})();
