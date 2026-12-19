// DEBUG catalogue only. Never included in production base.html.
import axe from 'axe-core';

window.AgroMegaDesignQA = {
    async run() {
        const root = document.querySelector('.ag-showcase');
        if (!root) throw new Error('Open the design-system catalogue first');
        const results = await axe.run(root, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] } });
        const failures = results.violations.map(item => ({
            rule: item.id, impact: item.impact, help: item.help,
            elements: item.nodes.map(node => ({ target: node.target, reason: node.failureSummary }))
        }));
        const all = [...root.querySelectorAll('[id]')];
        const ids = all.map(el => el.id);
        const duplicateIds = ids.filter((id, index) => ids.indexOf(id) !== index);
        const overflow = document.documentElement.scrollWidth > innerWidth;
        const overflowingCards = [...root.querySelectorAll('.ag-content-card')]
            .filter(el => el.scrollWidth > el.clientWidth).map(el => el.getAttribute('aria-labelledby'));
        return {
            passed: !failures.length && !duplicateIds.length && !overflow && !overflowingCards.length,
            width: innerWidth, axeVersion: axe.version, failures, duplicateIds, overflow, overflowingCards,
            needsReview: results.incomplete.map(item => ({ rule: item.id, targets: item.nodes.map(node => node.target) }))
        };
    }
};

const trigger = document.querySelector('[data-ag-run-audit]');
const output = document.querySelector('[data-ag-audit-result]');
trigger?.addEventListener('click', async () => {
    trigger.disabled = true;
    trigger.setAttribute('aria-busy', 'true');
    output.textContent = 'Перевіряємо компоненти…';
    try {
        const result = await window.AgroMegaDesignQA.run();
        output.textContent = JSON.stringify(result, null, 2);
    } catch (error) {
        output.textContent = `Перевірка не завершилася: ${error.message}`;
    } finally {
        trigger.disabled = false;
        trigger.removeAttribute('aria-busy');
    }
});
