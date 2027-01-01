// Embedded documents expose only report rendering primitives. WPF owns all dialogs and file I/O.
(() => {
    const engine = window.ReportExporter;
    const data = () => window.__CURRENT_REPORT_DATA__;
    const blocks = () => engine.discoverBlocks(document.querySelector('.report-rendered'), true);
    const cards = mode => engine.getCatalog(data(), mode).map(({id, name}) => ({id, name}));
    let job, pages;
    function catalog() {
        return {
            group: data().report_type === 'group',
            themes: Object.values(engine.THEMES).map(({key, name}) => ({key, name})),
            nine: cards('nine'), full: cards('full'),
            blocks: blocks().map(({key, label, kind}) => ({id:key, name:label, kind}))
        };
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
    function start(options) {
        const current = job = {state:'busy'};
        render(options).then(blob => new Promise((resolve,reject) => {
            if (!blob?.size) return reject(Error('生成的图片为空'));
            const reader = new FileReader();
            reader.onerror = () => reject(Error('读取图片失败'));
            reader.onload = () => resolve(reader.result.split(',')[1]);
            reader.readAsDataURL(blob);
        })).then(result => {
            current.data = result;
            current.state = 'ready';
        }).catch(e => {current.state = 'error'; current.error = String(e);});
        return true;
    }
    window.desktopRender = {
        catalog, start,
        status: () => ({state: job.state, error: job.error, length: job.data?.length || 0}),
        chunk: offset => job.data.slice(offset, offset + 524288),
        release: () => {job = pages = null;},
        async prepare() {
            await document.fonts.ready;
            await Promise.allSettled([...document.images].map(img => img.decode()));
            for (const chart of Object.values(Chart.instances)) chart.update('none');
            this.ready = true;
        }
    };
})();
