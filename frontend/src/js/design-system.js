// Shared interaction API. Components opt in through data-ag-* attributes.
const dialogTriggers = new WeakMap();
const observedDialogs = new WeakSet();
const initializedElements = new WeakSet();
const noticeTriggers = new WeakMap();

function openDialog(dialog, trigger) {
    if (!(dialog instanceof HTMLDialogElement) || dialog.open) return;
    dialogTriggers.set(dialog, trigger);
    if (!observedDialogs.has(dialog)) {
        dialog.addEventListener('close', () => {
            document.body.classList.toggle('ag-dialog-open', Boolean(document.querySelector('dialog.ag-dialog[open]')));
            const opener = dialogTriggers.get(dialog);
            if (opener?.isConnected) opener.focus();
            dialogTriggers.delete(dialog);
        });
        dialog.addEventListener('keydown', event => {
            if (event.key !== 'Tab') return;
            const controls = [...dialog.querySelectorAll('a[href], button, input, select, textarea, [tabindex]')]
                .filter(element => !element.disabled && element.tabIndex >= 0 && element.getClientRects().length);
            const first = controls[0];
            const last = controls[controls.length - 1];
            if (!first) {
                event.preventDefault();
                dialog.focus();
            } else if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        });
        observedDialogs.add(dialog);
    }
    dialog.returnValue = "";
    dialog.showModal();
    document.body.classList.add('ag-dialog-open');
}

const noticeTitles = {
    success: 'Готово',
    info: 'До уваги',
    warning: 'Потрібна увага',
    error: 'Не вдалося виконати дію'
};

function notify(message, { kind = 'info', title } = {}) {
    const variant = Object.hasOwn(noticeTitles, kind) ? kind : 'info';
    let region = document.querySelector('[data-ag-notifications]');
    if (!region) {
        region = document.createElement('div');
        region.className = 'ag-notifications';
        region.dataset.agNotifications = '';
        region.setAttribute('aria-label', 'Повідомлення');
        region.setAttribute('aria-live', 'polite');
        document.body.append(region);
    }
    const notice = document.createElement('div');
    notice.className = `ag-notice ag-notice--${variant}`;
    if (variant === 'error') notice.setAttribute('role', 'alert');
    const content = document.createElement('div');
    const heading = document.createElement('strong');
    heading.textContent = title || noticeTitles[variant];
    const text = document.createElement('p');
    text.textContent = message;
    content.append(heading, text);
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'ag-btn ag-btn--text ag-icon-btn';
    close.setAttribute('aria-label', 'Закрити повідомлення');
    close.dataset.agDismiss = '';
    close.textContent = '×';
    notice.append(content, close);
    noticeTriggers.set(notice, document.activeElement);
    region.append(notice);
    return notice;
}

function initializeTabs(root) {
    const tabs = [...root.querySelectorAll('[role="tab"]')];
    const available = tabs.filter(tab => !tab.disabled);
    function activate(tab, moveFocus = false) {
        for (const item of tabs) {
            const panel = document.getElementById(item.getAttribute('aria-controls'));
            const selected = item === tab;
            item.setAttribute('aria-selected', String(selected));
            item.tabIndex = selected ? 0 : -1;
            if (panel && root.contains(panel)) panel.hidden = !selected;
        }
        if (moveFocus) tab.focus();
    }
    for (const tab of available) {
        tab.addEventListener('click', () => activate(tab));
        tab.addEventListener('keydown', event => {
            const index = available.indexOf(tab);
            const destinations = {
                ArrowRight: available[(index + 1) % available.length],
                ArrowLeft: available[(index - 1 + available.length) % available.length],
                Home: available[0],
                End: available[available.length - 1]
            };
            if (!Object.hasOwn(destinations, event.key)) return;
            event.preventDefault();
            activate(destinations[event.key], true);
        });
    }
    const initial = available.find(tab => tab.getAttribute('aria-selected') === 'true') || available[0];
    if (initial) activate(initial);
}

function initialize(root = document) {
    const elements = [...root.querySelectorAll('[data-ag-tabs], [data-ag-indeterminate], img[data-ag-image]')];
    if (root.matches?.('[data-ag-tabs], [data-ag-indeterminate], img[data-ag-image]')) elements.unshift(root);
    for (const element of elements) {
        if (initializedElements.has(element)) continue;
        if (element.matches('[data-ag-tabs]')) initializeTabs(element);
        else if (element.matches('img[data-ag-image]')) {
            const media = element.closest('.ag-media');
            const showFallback = () => {
                element.hidden = true;
                if (media && element.alt) {
                    const fallback = media.querySelector('.ag-media__fallback')?.textContent.trim();
                    media.setAttribute('role', 'img');
                    media.setAttribute('aria-label', [element.alt, fallback].filter(Boolean).join('. '));
                }
            };
            element.addEventListener('error', showFallback);
            element.addEventListener('load', () => {
                element.hidden = false;
                media?.removeAttribute('role');
                media?.removeAttribute('aria-label');
            });
            if (element.complete && !element.naturalWidth) showFallback();
        } else element.indeterminate = true;
        initializedElements.add(element);
    }
}
initialize();

document.addEventListener('click', event => {
    const opener = event.target.closest('[data-ag-open-dialog]');
    if (opener) {
        openDialog(document.getElementById(opener.dataset.agOpenDialog), opener);
        return;
    }
    const closer = event.target.closest('[data-ag-close-dialog]');
    if (closer) {
        closer.closest('dialog')?.close();
        return;
    }
    const dismiss = event.target.closest('[data-ag-dismiss]');
    if (dismiss) {
        const notice = dismiss.closest('.ag-notice');
        const trigger = noticeTriggers.get(notice);
        const restoreFocus = notice?.contains(document.activeElement);
        notice?.remove();
        if (restoreFocus && trigger?.isConnected) trigger.focus();
    }
    const notification = event.target.closest('[data-ag-notify]');
    if (notification) notify(notification.dataset.agNotify, { kind: notification.dataset.agNoticeKind });
});

document.addEventListener('pointerdown', event => {
    document.querySelectorAll('[data-ag-account][open]').forEach(menu => {
        if (!menu.contains(event.target)) menu.open = false;
    });
});
document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    document.querySelectorAll('[data-ag-account][open]').forEach(menu => {
        menu.open = false;
        menu.querySelector('summary').focus();
    });
});
document.addEventListener('change', event => {
    const input = event.target.closest('[data-ag-file]');
    if (!input) return;
    const output = document.getElementById(input.getAttribute('aria-describedby'));
    if (output) output.textContent = input.files.length ? [...input.files].map(file => file.name).join(', ') : 'Файли не вибрані.';
});

window.AgroMegaUI = { initialize, openDialog, notify };
