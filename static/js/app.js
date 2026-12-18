/* Shared client-side helpers for Recipe Manager */

(function () {
    'use strict';

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? meta.getAttribute('content') || '' : '';
    }

    function escapeHtml(value) {
        const div = document.createElement('div');
        div.textContent = value == null ? '' : String(value);
        return div.innerHTML;
    }

    async function apiFetch(url, options) {
        const opts = Object.assign({ credentials: 'same-origin' }, options || {});
        const headers = Object.assign({}, opts.headers || {});
        const method = (opts.method || 'GET').toUpperCase();

        if (method !== 'GET' && method !== 'HEAD') {
            headers['X-CSRF-Token'] = getCsrfToken();
        }
        if (opts.body && typeof opts.body === 'object' && !(opts.body instanceof FormData)) {
            headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(opts.body);
        }
        opts.headers = headers;

        const response = await fetch(url, opts);
        const data = await response.json().catch(function () {
            return { ok: false, error: 'Invalid server response' };
        });
        if (!response.ok || data.ok === false) {
            throw new Error(data.error || 'Request failed (' + response.status + ')');
        }
        return data;
    }

    window.RecipeApp = {
        getCsrfToken: getCsrfToken,
        escapeHtml: escapeHtml,
        apiFetch: apiFetch,
    };

    document.addEventListener('DOMContentLoaded', function () {
        const toggle = document.getElementById('nav-toggle');
        const nav = document.getElementById('nav-links');
        if (toggle && nav) {
            toggle.addEventListener('click', function () {
                const expanded = nav.classList.toggle('open');
                toggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
            });
        }
    });
})();
