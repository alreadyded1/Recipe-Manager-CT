/* Pantry Manager, Expiry/Low-Stock Alerts & Pantry History client interactions */

(function () {
    'use strict';

    const { apiFetch, escapeHtml } = window.RecipeApp;
    const config = window.PANTRY_CONFIG || {};

    let items = Array.isArray(config.items) ? config.items.slice() : [];
    let historyEntries = Array.isArray(config.history) ? config.history.slice() : [];
    const allIngredients = Array.isArray(config.ingredients) ? config.ingredients : [];

    const ingredientById = new Map();
    allIngredients.forEach(function (ing) {
        ingredientById.set(String(ing.id), ing);
    });

    let pantryFilter = '';
    let historyFilter = '';

    const statusBanner = document.getElementById('pantry-status');
    const alertsBanner = document.getElementById('pantry-alerts-banner');
    const form = document.getElementById('pantry-form');
    const formTitle = document.getElementById('pantry-form-title');
    const pantryIdInput = document.getElementById('pantry-id');
    const ingSelect = document.getElementById('pantry-ingredient-select');
    const ingInfoBox = document.getElementById('pantry-ingredient-info');
    const qtyInput = document.getElementById('pantry-quantity');
    const unitSelect = document.getElementById('pantry-measurement');
    const expInput = document.getElementById('pantry-expiration');
    const lowThreshInput = document.getElementById('pantry-low-threshold');
    const brandInput = document.getElementById('pantry-brand');
    const productInput = document.getElementById('pantry-product');
    const storeInput = document.getElementById('pantry-store');
    const costInput = document.getElementById('pantry-cost');
    const lotInput = document.getElementById('pantry-lot-number');
    const saveBtn = document.getElementById('save-pantry-btn');
    const cancelBtn = document.getElementById('cancel-pantry-btn');

    const pantrySearch = document.getElementById('pantry-search');
    const pantryCount = document.getElementById('pantry-count');
    const pantryTable = document.getElementById('pantry-table');
    const pantryTbody = document.getElementById('pantry-tbody');
    const pantryEmpty = document.getElementById('pantry-empty');

    const historySearch = document.getElementById('pantry-history-search');
    const historyCount = document.getElementById('pantry-history-count');
    const historyContainer = document.getElementById('pantry-history-container');

    let statusTimer = null;

    function showStatus(message, type) {
        statusBanner.textContent = message;
        statusBanner.className = 'message ' + (type || 'info');
        statusBanner.hidden = false;
        clearTimeout(statusTimer);
        if (type === 'success' || type === 'info') {
            statusTimer = setTimeout(function () {
                statusBanner.hidden = true;
            }, 4000);
        }
    }

    function fmt(val, decimals) {
        const n = Number(val);
        return Number.isFinite(n) ? n.toFixed(decimals) : (0).toFixed(decimals);
    }

    function renderAlertsBanner() {
        if (!alertsBanner) return;
        const expired = items.filter(function (i) { return i.expiry_status === 'expired'; });
        const expiringSoon = items.filter(function (i) { return i.expiry_status === 'expiring_soon'; });
        const lowStock = items.filter(function (i) { return i.is_low_stock; });

        if (!expired.length && !expiringSoon.length && !lowStock.length) {
            alertsBanner.hidden = true;
            alertsBanner.innerHTML = '';
            return;
        }

        const lines = [];
        if (expired.length) {
            lines.push(
                '<div class="alert-line alert-line-danger"><strong>Expired (' + expired.length + '):</strong> ' +
                expired.map(function (i) { return escapeHtml(i.ingredient_name) + ' (' + escapeHtml(i.expiration_date) + ')'; }).join(', ') +
                '</div>'
            );
        }
        if (expiringSoon.length) {
            lines.push(
                '<div class="alert-line alert-line-warn"><strong>Expiring Soon (' + expiringSoon.length + '):</strong> ' +
                expiringSoon.map(function (i) {
                    const d = i.days_until_expiry === 0 ? 'today' : 'in ' + i.days_until_expiry + 'd';
                    return escapeHtml(i.ingredient_name) + ' (' + d + ')';
                }).join(', ') +
                '</div>'
            );
        }
        if (lowStock.length) {
            lines.push(
                '<div class="alert-line alert-line-low"><strong>Low Stock (' + lowStock.length + '):</strong> ' +
                lowStock.map(function (i) {
                    return escapeHtml(i.ingredient_name) + ' (' + fmt(i.quantity, 2) + ' ' + escapeHtml(i.measurement) + ')';
                }).join(', ') +
                '</div>'
            );
        }

        alertsBanner.innerHTML = lines.join('');
        alertsBanner.hidden = false;
    }

    function updateIngredientPreview(autoSetUnit) {
        const ing = ingredientById.get(ingSelect.value);
        if (!ing) {
            ingInfoBox.hidden = true;
            return;
        }
        document.getElementById('pantry-info-serving').textContent =
            ing.serving_size + ' ' + ing.serving_measurement;
        document.getElementById('pantry-info-calories').textContent = fmt(ing.calories, 1);
        document.getElementById('pantry-info-protein').textContent = fmt(ing.protein, 1);
        document.getElementById('pantry-info-carbs').textContent = fmt(ing.carbs, 1);
        document.getElementById('pantry-info-sugar').textContent = fmt(ing.sugar, 1);
        if (autoSetUnit) {
            unitSelect.value = ing.serving_measurement;
        }
        ingInfoBox.hidden = false;
    }

    function sortItems() {
        items.sort(function (a, b) {
            return a.ingredient_name.localeCompare(b.ingredient_name, undefined, { sensitivity: 'base' });
        });
    }

    function renderStatusCell(it) {
        const badges = [];
        if (it.expiry_status === 'expired') {
            badges.push('<span class="pantry-badge badge-expired">Expired ' + escapeHtml(it.expiration_date) + '</span>');
        } else if (it.expiry_status === 'expiring_soon') {
            const label = it.days_until_expiry === 0 ? 'Expires today' : 'Exp in ' + it.days_until_expiry + 'd';
            badges.push('<span class="pantry-badge badge-expiring">' + escapeHtml(label) + ' (' + escapeHtml(it.expiration_date) + ')</span>');
        } else if (it.expiration_date) {
            badges.push('<span class="expiry-ok-date">' + escapeHtml(it.expiration_date) + '</span>');
        }

        if (it.is_low_stock) {
            badges.push('<span class="pantry-badge badge-low">Low Stock</span>');
        }
        return badges.length ? badges.join(' ') : '&mdash;';
    }

    function renderPantryTable() {
        renderAlertsBanner();

        const query = pantryFilter.trim().toLowerCase();
        const visible = query
            ? items.filter(function (it) {
                  return (
                      it.ingredient_name.toLowerCase().includes(query) ||
                      (it.brand || '').toLowerCase().includes(query) ||
                      (it.product || '').toLowerCase().includes(query) ||
                      (it.store || '').toLowerCase().includes(query)
                  );
              })
            : items;

        pantryCount.textContent = query
            ? '(' + visible.length + ' of ' + items.length + ')'
            : '(' + items.length + ')';

        if (visible.length === 0) {
            pantryTable.hidden = true;
            pantryEmpty.hidden = false;
            pantryEmpty.textContent = query
                ? 'No pantry items match "' + pantryFilter.trim() + '".'
                : 'Your pantry is empty. Add ingredients above to start tracking your stock.';
            pantryTbody.innerHTML = '';
            return;
        }

        pantryTable.hidden = false;
        pantryEmpty.hidden = true;

        pantryTbody.innerHTML = visible
            .map(function (it) {
                const rowClass =
                    it.expiry_status === 'expired'
                        ? 'pantry-row-expired'
                        : it.expiry_status === 'expiring_soon' || it.is_low_stock
                        ? 'pantry-row-warning'
                        : '';
                const costStr = Number(it.cost) > 0 ? '$' + fmt(it.cost, 2) : '&mdash;';
                const threshHint =
                    it.low_stock_threshold != null
                        ? '<div class="thresh-hint">Alert &le; ' + fmt(it.low_stock_threshold, 2) + '</div>'
                        : '';

                return (
                    '<tr data-id="' + it.id + '" class="' + rowClass + '">' +
                        '<td><strong>' + escapeHtml(it.ingredient_name) + '</strong></td>' +
                        '<td>' + fmt(it.quantity, 2) + ' ' + escapeHtml(it.measurement) + threshHint + '</td>' +
                        '<td>' + renderStatusCell(it) + '</td>' +
                        '<td>' + (it.brand ? escapeHtml(it.brand) : '&mdash;') + '</td>' +
                        '<td>' + (it.product ? escapeHtml(it.product) : '&mdash;') + '</td>' +
                        '<td>' + (it.store ? escapeHtml(it.store) : '&mdash;') + '</td>' +
                        '<td>' + (it.lot_number ? escapeHtml(it.lot_number) : '&mdash;') + '</td>' +
                        '<td>' + costStr + '</td>' +
                        '<td class="actions-cell">' +
                            '<button type="button" class="btn btn-sm btn-primary edit-pantry-btn" data-id="' + it.id + '">Edit</button>' +
                            '<button type="button" class="btn btn-sm btn-danger delete-pantry-btn" data-id="' + it.id + '">Delete</button>' +
                        '</td>' +
                    '</tr>'
                );
            })
            .join('');
    }

    function formatHistoryDate(ts) {
        if (!ts) return '';
        const parsed = new Date(ts.replace(' ', 'T') + 'Z');
        if (Number.isNaN(parsed.getTime())) return ts;
        return (
            parsed.toLocaleDateString() +
            ' ' +
            parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        );
    }

    function renderHistory() {
        const query = historyFilter.trim().toLowerCase();
        const visible = query
            ? historyEntries.filter(function (e) {
                  return (
                      e.ingredient_name.toLowerCase().includes(query) ||
                      (e.notes || '').toLowerCase().includes(query)
                  );
              })
            : historyEntries;

        historyCount.textContent =
            visible.length === 0
                ? ''
                : query
                ? '(' + visible.length + ' of ' + historyEntries.length + ' entries)'
                : '(' + visible.length + ' entries)';

        if (visible.length === 0) {
            historyContainer.innerHTML =
                '<p class="empty-state" style="margin:0;">' +
                (query
                    ? 'No history entries match "' + escapeHtml(historyFilter.trim()) + '".'
                    : 'No history yet. Changes you make to your pantry will appear here.') +
                '</p>';
            return;
        }

        const labels = { add: 'Added', update: 'Updated', delete: 'Removed', bake: 'Baked' };
        const classes = {
            add: 'history-action-add',
            update: 'history-action-update',
            delete: 'history-action-delete',
            bake: 'history-action-bake',
        };

        const rowsHtml = visible
            .map(function (e) {
                const action = e.action || 'update';
                const qtyPrefix = action === 'bake' ? '&minus;' : '';
                const costStr = Number(e.cost) > 0 ? '$' + fmt(e.cost, 2) : '&mdash;';
                return (
                    '<tr>' +
                        '<td class="history-date">' + escapeHtml(formatHistoryDate(e.created_at)) + '</td>' +
                        '<td><strong>' + escapeHtml(e.ingredient_name) + '</strong></td>' +
                        '<td><span class="history-action ' + (classes[action] || '') + '">' + escapeHtml(labels[action] || action) + '</span></td>' +
                        '<td>' + qtyPrefix + fmt(e.quantity, 2) + ' ' + escapeHtml(e.measurement) + '</td>' +
                        '<td>' + (e.brand ? escapeHtml(e.brand) : '&mdash;') + '</td>' +
                        '<td>' + (e.store ? escapeHtml(e.store) : '&mdash;') + '</td>' +
                        '<td>' + costStr + '</td>' +
                        '<td>' + (e.notes ? escapeHtml(e.notes) : '&mdash;') + '</td>' +
                    '</tr>'
                );
            })
            .join('');

        historyContainer.innerHTML =
            '<table class="pantry-history-table">' +
                '<thead><tr>' +
                    '<th>Date</th><th>Ingredient</th><th>Action</th><th>Quantity</th>' +
                    '<th>Brand</th><th>Store</th><th>Cost</th><th>Notes</th>' +
                '</tr></thead>' +
                '<tbody>' + rowsHtml + '</tbody>' +
            '</table>';
    }

    async function refreshHistory() {
        try {
            const data = await apiFetch('/api/pantry/history');
            historyEntries = data.history || [];
            renderHistory();
        } catch (err) {
            // Non-fatal
        }
    }

    function resetForm() {
        form.reset();
        pantryIdInput.value = '';
        ingInfoBox.hidden = true;
        formTitle.textContent = 'Add / Update Pantry Item';
        saveBtn.textContent = 'Save Pantry Item';
        cancelBtn.hidden = true;
    }

    ingSelect.addEventListener('change', function () {
        updateIngredientPreview(!pantryIdInput.value);
    });

    form.addEventListener('submit', async function (event) {
        event.preventDefault();

        const ingredientId = ingSelect.value;
        if (!ingredientId) {
            showStatus('Please select an ingredient.', 'error');
            ingSelect.focus();
            return;
        }
        if (qtyInput.value === '' || Number(qtyInput.value) < 0) {
            showStatus('Please enter a valid non-negative quantity.', 'error');
            qtyInput.focus();
            return;
        }

        const payload = {
            ingredient_id: Number(ingredientId),
            quantity: Number(qtyInput.value),
            measurement: unitSelect.value,
            expiration_date: expInput.value || '',
            low_stock_threshold: lowThreshInput.value !== '' ? Number(lowThreshInput.value) : null,
            cost: costInput.value ? Number(costInput.value) : 0,
            brand: brandInput.value.trim(),
            product: productInput.value.trim(),
            store: storeInput.value.trim(),
            lot_number: lotInput.value.trim(),
        };

        const editingId = pantryIdInput.value ? Number(pantryIdInput.value) : null;
        const url = editingId ? '/api/pantry/' + editingId : '/api/pantry';
        const method = editingId ? 'PUT' : 'POST';

        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving...';

        try {
            const data = await apiFetch(url, { method: method, body: payload });
            const saved = data.item;
            const idx = items.findIndex(function (it) {
                return it.id === saved.id;
            });
            if (idx >= 0) {
                items[idx] = saved;
            } else {
                items.push(saved);
            }
            sortItems();
            renderPantryTable();
            resetForm();
            showStatus(
                (data.action === 'added' ? 'Added ' : 'Updated ') + '"' + saved.ingredient_name + '" in pantry.',
                'success'
            );
            refreshHistory();
        } catch (err) {
            showStatus(err.message || 'Could not save pantry item.', 'error');
        } finally {
            saveBtn.disabled = false;
            saveBtn.textContent = pantryIdInput.value ? 'Update Pantry Item' : 'Save Pantry Item';
        }
    });

    cancelBtn.addEventListener('click', resetForm);

    pantryTbody.addEventListener('click', async function (event) {
        const editBtn = event.target.closest('.edit-pantry-btn');
        if (editBtn) {
            const pid = Number(editBtn.getAttribute('data-id'));
            const found = items.find(function (it) {
                return it.id === pid;
            });
            if (!found) return;

            pantryIdInput.value = String(found.id);
            ingSelect.value = String(found.ingredient_id);
            updateIngredientPreview(false);
            qtyInput.value = String(found.quantity);
            unitSelect.value = found.measurement;
            expInput.value = found.expiration_date || '';
            lowThreshInput.value = found.low_stock_threshold != null ? String(found.low_stock_threshold) : '';
            brandInput.value = found.brand || '';
            productInput.value = found.product || '';
            storeInput.value = found.store || '';
            costInput.value = found.cost ? String(found.cost) : '';
            lotInput.value = found.lot_number || '';

            formTitle.textContent = 'Edit Pantry Item';
            saveBtn.textContent = 'Update Pantry Item';
            cancelBtn.hidden = false;
            form.scrollIntoView({ behavior: 'smooth', block: 'start' });
            qtyInput.focus();
            return;
        }

        const deleteBtn = event.target.closest('.delete-pantry-btn');
        if (deleteBtn) {
            const pid = Number(deleteBtn.getAttribute('data-id'));
            const found = items.find(function (it) {
                return it.id === pid;
            });
            const label = found ? '"' + found.ingredient_name + '"' : 'this item';
            if (!window.confirm('Remove ' + label + ' from your pantry?')) return;

            deleteBtn.disabled = true;
            try {
                await apiFetch('/api/pantry/' + pid, { method: 'DELETE' });
                items = items.filter(function (it) {
                    return it.id !== pid;
                });
                if (Number(pantryIdInput.value) === pid) {
                    resetForm();
                }
                renderPantryTable();
                showStatus('Removed ' + label + ' from pantry.', 'success');
                refreshHistory();
            } catch (err) {
                deleteBtn.disabled = false;
                showStatus(err.message || 'Could not delete pantry item.', 'error');
            }
        }
    });

    pantrySearch.addEventListener('input', function () {
        pantryFilter = pantrySearch.value;
        renderPantryTable();
    });

    historySearch.addEventListener('input', function () {
        historyFilter = historySearch.value;
        renderHistory();
    });

    sortItems();
    renderPantryTable();
    renderHistory();
})();
