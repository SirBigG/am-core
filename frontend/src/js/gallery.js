import 'bootstrap/js/dist/dropdown';
const SmartPhoto = require('smartphoto/js/smartphoto');

function advertGalleryKeyboard(trigger) {
    // The label passes through both the template parser and HTML parsing.
    const label = trigger.getAttribute('aria-label').replace(/[&"<>\\{}]/g, character =>
        `&#${character.codePointAt(0)};`
    );

    class AdvertGallery extends SmartPhoto {
        addTemplate(id, html) {
            // SmartPhoto reconciles the dialog's attributes on every render.
            const modalAttributes = `<!-- BEGIN hide:empty --> aria-modal="true" aria-label="${label}"<!-- END hide:empty -->`;
            super.addTemplate(id, html.replace('role="dialog"', () => modalAttributes + ' role="dialog"'));
        }
    }

    const gallery = new AdvertGallery('.js-smartPhoto');
    let dialog;
    let background = [];
    let closing = false;
    let scrollPosition;

    trigger.addEventListener('click', () => {
        scrollPosition = [window.scrollX, window.scrollY];
    }, true);

    function tabbableControls() {
        return Array.from(dialog.querySelectorAll('button, a[href]')).filter(control =>
            control.tabIndex >= 0 &&
            !control.closest('[aria-hidden="true"]') &&
            control.getClientRects().length > 0
        );
    }

    function handleKey(event) {
        if (event.key === 'Tab') {
            const controls = tabbableControls();
            const next = event.shiftKey ? controls[controls.length - 1] : controls[0];
            const edge = event.shiftKey ? controls[0] : controls[controls.length - 1];
            if (document.activeElement === edge || !controls.includes(document.activeElement)) {
                event.preventDefault();
                if (next) next.focus({ preventScroll: true });
            }
            return;
        }

        const { key } = event;
        if (event.altKey || event.ctrlKey || event.metaKey) return;
        if (key !== 'Escape' && key !== 'ArrowLeft' && key !== 'ArrowRight') return;

        // Handle the same keys on every device before SmartPhoto's desktop
        // listener sees them, so desktop navigation doesn't run twice.
        event.preventDefault();
        event.stopPropagation();
        if (closing) return;

        if (key === 'Escape') {
            closing = true;
            gallery.hidePhoto();
            return;
        }

        // Reuse the library's arrow actions, including its endpoint state.
        const direction = key === 'ArrowLeft' ? 'left' : 'right';
        const arrow = dialog.querySelector('.smartphoto-arrow-' + direction + ':not([aria-hidden="true"]) a');
        if (arrow) arrow.click();
    }

    gallery.on('open', event => {
        if (dialog) return;
        if (!scrollPosition) scrollPosition = [window.scrollX, window.scrollY];
        dialog = event.currentTarget;
        background = Array.from(document.body.children).filter(element =>
            element !== dialog.parentElement && !element.inert
        );
        dialog.querySelector('.smartphoto-dismiss').focus({ preventScroll: true });
        background.forEach(element => { element.inert = true; });
        document.addEventListener('keydown', handleKey, true);
    });

    gallery.on('change', () => {
        if (dialog && !tabbableControls().includes(document.activeElement)) {
            dialog.querySelector('.smartphoto-dismiss').focus({ preventScroll: true });
        }
    });

    gallery.on('close', () => {
        if (!dialog) return;
        document.removeEventListener('keydown', handleKey, true);
        background.forEach(element => { element.inert = false; });
        background = [];
        dialog = null;
        closing = false;
        trigger.focus({ preventScroll: true });
        const [left, top] = scrollPosition;
        window.scrollTo({ left, top, behavior: 'instant' });
        scrollPosition = null;
    });
}

window.addEventListener('DOMContentLoaded', () => {
    const trigger = document.querySelector('[data-advert-gallery-main]');
    if (trigger) advertGalleryKeyboard(trigger);
    else new SmartPhoto('.js-smartPhoto');
});
