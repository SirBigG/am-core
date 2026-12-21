import 'bootstrap/js/dist/dropdown';
const SmartPhoto = require('smartphoto/js/smartphoto');

function advertGalleryKeyboard(trigger) {
    // The label passes through both the template parser and HTML parsing.
    const escapeTemplate = value => value.replace(/[&"<>\\{}]/g, character =>
        `&#${character.codePointAt(0)};`
    );
    const label = escapeTemplate(trigger.getAttribute('aria-label'));
    const fallback = escapeTemplate(trigger.querySelector('.ag-media__fallback').textContent.trim());

    class AdvertGallery extends SmartPhoto {
        _initPhoto() {
            // A slide or neighbor can finish loading after the user closes the
            // lightbox. The library's async callback must not reopen it.
            if (this.closed) return;
            super._initPhoto();
        }

        hidePhoto(direction) {
            if (this.closed) return;
            this.closed = true;
            super.hidePhoto(direction);
        }

        async _loadItem(item) {
            await super._loadItem(item);
            if (!item.loaded) {
                // SmartPhoto otherwise treats an unsuccessful request as an
                // indefinitely pending slide and retries it on navigation.
                item.failed = true;
                item.loaded = true;
            }
        }

        addAppearEffect(element, item) {
            // A failed preview is replaced by the shared fallback. Its hidden
            // image has no dimensions from which to animate the lightbox.
            if (item.failed || !element.querySelector('img')?.offsetWidth) {
                this.data.appear = true;
                return;
            }
            super.addAppearEffect(element, item);
        }

        _doHideEffect(direction) {
            // The library animates the current image before dispatching close;
            // a terminal fallback (or loading slide) has no such image.
            if (!this._getElementByQuery('.current .smartphoto-img')) return Promise.resolve();
            return super._doHideEffect(direction);
        }

        addTemplate(id, html) {
            // SmartPhoto reconciles the dialog's attributes on every render.
            const modalAttributes = `<!-- BEGIN hide:empty --> aria-modal="true" aria-label="${label}"<!-- END hide:empty -->`;
            const failedSlide = `<!-- BEGIN failed:exist -->
                <div class="ag-media position-absolute top-50 start-50 translate-middle w-50 text-wrap">
                    <span class="ag-media__fallback" role="status">${fallback}</span>
                </div><!-- END failed:exist -->`;
            super.addTemplate(id, html
                .replace('role="dialog"', () => modalAttributes + ' role="dialog"')
                .replace('<!-- BEGIN processed:exist -->', () => failedSlide + '<!-- BEGIN processed:exist --><!-- BEGIN failed:empty -->')
                .replace('<!-- END processed:exist -->', '<!-- END failed:empty --><!-- END processed:exist -->'));
        }
    }

    const gallery = new AdvertGallery('.js-smartPhoto');
    let dialog;
    let background = [];
    let opening = false;
    let closing = false;
    let scrollPosition;

    trigger.addEventListener('click', event => {
        if (opening || dialog || closing) {
            event.preventDefault();
            event.stopImmediatePropagation();
            return;
        }
        opening = true;
        gallery.closed = false;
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
        if (closing || gallery.closed) return;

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
        opening = false;
        if (gallery.closed) return;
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
        opening = false;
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
