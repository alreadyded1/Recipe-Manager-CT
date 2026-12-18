/* Settings page: WordPress JSON export dry-run & import handler */

(function () {
    'use strict';

    const { apiFetch, escapeHtml } = window.RecipeApp;

    const form = document.getElementById('wp-import-form');
    const fileInput = document.getElementById('wp-export-file');
    const overwriteCheck = document.getElementById('wp-import-overwrite');
    const dryRunBtn = document.getElementById('wp-dry-run-btn');
    const importBtn = document.getElementById('wp-import-btn');
    const statusBanner = document.getElementById('import-status');
    const resultsBox = document.getElementById('import-results');

    if (!form) return;

    function showStatus(message, type) {
        statusBanner.textContent = message;
        statusBanner.className = 'message ' + (type || 'info');
        statusBanner.hidden = false;
    }

    function renderSummary(summary) {
        const heading = summary.dry_run
            ? 'Dry Run Preview (No Changes Written)'
            : 'Import Complete';

        let metaHtml = '';
        if (summary.source_site || summary.exported_at) {
            metaHtml =
                '<p class="import-meta">' +
                (summary.source_site ? 'Source: <strong>' + escapeHtml(summary.source_site) + '</strong>' : '') +
                (summary.source_site && summary.exported_at ? ' &middot; ' : '') +
                (summary.exported_at ? 'Exported: ' + escapeHtml(summary.exported_at) : '') +
                '</p>';
        }

        const warnings = Array.isArray(summary.warnings) ? summary.warnings : [];
        const warningsHtml = warnings.length
            ? '<div class="import-warnings"><strong>Warnings (' + warnings.length + '):</strong><ul>' +
              warnings.map(function (w) { return '<li>' + escapeHtml(w) + '</li>'; }).join('') +
              '</ul></div>'
            : '';

        resultsBox.innerHTML =
            '<h4>' + escapeHtml(heading) + '</h4>' +
            metaHtml +
            '<table class="data-table import-summary-table">' +
                '<thead><tr><th>Section</th><th>' + (summary.dry_run ? 'Will Import' : 'Imported') + '</th><th>Skipped</th></tr></thead>' +
                '<tbody>' +
                    '<tr><td>Ingredients</td><td><strong>' + summary.ingredients_imported + '</strong></td><td>' + summary.ingredients_skipped + '</td></tr>' +
                    '<tr><td>Recipes</td><td><strong>' + summary.recipes_imported + '</strong></td><td>' + summary.recipes_skipped + '</td></tr>' +
                    '<tr><td>Pantry Items</td><td><strong>' + summary.pantry_imported + '</strong></td><td>' + summary.pantry_skipped + '</td></tr>' +
                    '<tr><td>Pantry History</td><td><strong>' + summary.history_imported + '</strong></td><td>' + summary.history_skipped + '</td></tr>' +
                '</tbody>' +
            '</table>' +
            warningsHtml;
        resultsBox.hidden = false;
    }

    async function runImport(dryRun) {
        statusBanner.hidden = true;
        const file = fileInput.files && fileInput.files[0];
        if (!file) {
            showStatus('Please choose a WordPress export .json file first.', 'error');
            fileInput.focus();
            return;
        }

        if (!dryRun && !window.confirm('Import data from "' + file.name + '" into this Recipe Manager database?')) {
            return;
        }

        const formData = new FormData();
        formData.append('file', file);
        formData.append('dry_run', dryRun ? '1' : '0');
        formData.append('overwrite', overwriteCheck.checked ? '1' : '0');

        dryRunBtn.disabled = true;
        importBtn.disabled = true;
        importBtn.textContent = dryRun ? 'Import Data' : 'Importing...';
        dryRunBtn.textContent = dryRun ? 'Checking...' : 'Preview (Dry Run)';

        try {
            const data = await apiFetch('/api/import/wordpress', {
                method: 'POST',
                body: formData,
            });
            renderSummary(data.summary);
            if (!dryRun && data.stats) {
                document.getElementById('stat-ingredients').textContent = String(data.stats.ingredients);
                document.getElementById('stat-recipes').textContent = String(data.stats.recipes);
                document.getElementById('stat-pantry').textContent = String(data.stats.pantry_items);
                document.getElementById('stat-plans').textContent = String(data.stats.baking_plans);
                showStatus('WordPress data imported successfully!', 'success');
            } else {
                showStatus('Dry run finished — review the preview below before importing.', 'info');
            }
        } catch (err) {
            showStatus(err.message || 'Import failed.', 'error');
        } finally {
            dryRunBtn.disabled = false;
            importBtn.disabled = false;
            dryRunBtn.textContent = 'Preview (Dry Run)';
            importBtn.textContent = 'Import Data';
        }
    }

    dryRunBtn.addEventListener('click', function () {
        runImport(true);
    });

    form.addEventListener('submit', function (event) {
        event.preventDefault();
        runImport(false);
    });
})();
