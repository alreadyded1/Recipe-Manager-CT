/* Ingredient Database client interactions */

(function () {
    'use strict';

    const { apiFetch, escapeHtml } = window.RecipeApp;

    let ingredients = Array.isArray(window.INITIAL_INGREDIENTS) ? window.INITIAL_INGREDIENTS.slice() : [];
    let filterText = '';

    const form = document.getElementById('ingredient-form');
    const formTitle = document.getElementById('ingredient-form-title');
    const statusBanner = document.getElementById('ingredient-status');
    const idInput = document.getElementById('ingredient-id');
    const nameInput = document.getElementById('ingredient-name');
    const servingSizeInput = document.getElementById('serving-size');
    const servingMeasurementSelect = document.getElementById('serving-measurement');
    const caloriesInput = document.getElementById('ingredient-calories');
    const proteinInput = document.getElementById('ingredient-protein');
    const carbsInput = document.getElementById('ingredient-carbs');
    const sugarInput = document.getElementById('ingredient-sugar');
    const costInput = document.getElementById('ingredient-cost');
    const gramsPerCupInput = document.getElementById('ingredient-grams-per-cup');
    const saveBtn = document.getElementById('save-ingredient-btn');
    const cancelBtn = document.getElementById('cancel-ingredient-btn');

    const searchInput = document.getElementById('ingredient-search');
    const countBadge = document.getElementById('ingredients-count');
    const table = document.getElementById('ingredients-table');
    const tbody = document.getElementById('ingredients-tbody');
    const emptyState = document.getElementById('ingredients-empty');

    let statusTimer = null;

    function showStatus(message, type) {
        if (!statusBanner) return;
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

    function fmtNumber(val, decimals) {
        const num = Number(val);
        if (!Number.isFinite(num)) return (0).toFixed(decimals);
        return num.toFixed(decimals);
    }

    function fmtServing(size) {
        const num = Number(size);
        if (!Number.isFinite(num)) return '0';
        return Number.isInteger(num) ? String(num) : num.toFixed(2).replace(/\.?0+$/, '');
    }

    function sortIngredients() {
        ingredients.sort(function (a, b) {
            return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
        });
    }

    function renderTable() {
        const query = filterText.trim().toLowerCase();
        const visible = query
            ? ingredients.filter(function (ing) {
                  return ing.name.toLowerCase().includes(query);
              })
            : ingredients;

        countBadge.textContent = query
            ? '(' + visible.length + ' of ' + ingredients.length + ')'
            : '(' + ingredients.length + ')';

        if (visible.length === 0) {
            table.hidden = true;
            emptyState.hidden = false;
            emptyState.textContent = query
                ? 'No ingredients match "' + filterText.trim() + '".'
                : 'No ingredients added yet. Start by adding your first ingredient above!';
            tbody.innerHTML = '';
            return;
        }

        table.hidden = false;
        emptyState.hidden = true;

        tbody.innerHTML = visible
            .map(function (ing) {
                return (
                    '<tr data-id="' + ing.id + '">' +
                        '<td><strong>' + escapeHtml(ing.name) + '</strong></td>' +
                        '<td>' + escapeHtml(fmtServing(ing.serving_size) + ' ' + ing.serving_measurement) + '</td>' +
                        '<td>' + fmtNumber(ing.calories, 2) + '</td>' +
                        '<td>' + fmtNumber(ing.protein, 2) + 'g</td>' +
                        '<td>' + fmtNumber(ing.carbs, 2) + 'g</td>' +
                        '<td>' + fmtNumber(ing.sugar, 2) + 'g</td>' +
                        '<td>$' + fmtNumber(ing.cost_per_unit, 2) + '</td>' +
                        '<td>' + (ing.grams_per_cup ? fmtServing(ing.grams_per_cup) + 'g' : '&mdash;') + '</td>' +
                        '<td class="actions-cell">' +
                            '<button type="button" class="btn btn-sm btn-primary edit-ingredient-btn" data-id="' + ing.id + '">Edit</button>' +
                            '<button type="button" class="btn btn-sm btn-danger delete-ingredient-btn" data-id="' + ing.id + '">Delete</button>' +
                        '</td>' +
                    '</tr>'
                );
            })
            .join('');
    }

    function resetForm() {
        form.reset();
        idInput.value = '';
        formTitle.textContent = 'Add Ingredient';
        saveBtn.textContent = 'Save Ingredient';
        cancelBtn.hidden = true;
    }

    function loadIngredientIntoForm(ing) {
        idInput.value = String(ing.id);
        nameInput.value = ing.name;
        servingSizeInput.value = ing.serving_size;
        servingMeasurementSelect.value = ing.serving_measurement;
        caloriesInput.value = ing.calories;
        proteinInput.value = ing.protein;
        carbsInput.value = ing.carbs;
        sugarInput.value = ing.sugar;
        costInput.value = ing.cost_per_unit;
        gramsPerCupInput.value = ing.grams_per_cup != null ? ing.grams_per_cup : '';

        formTitle.textContent = 'Edit Ingredient';
        saveBtn.textContent = 'Update Ingredient';
        cancelBtn.hidden = false;
        form.scrollIntoView({ behavior: 'smooth', block: 'start' });
        nameInput.focus();
    }

    form.addEventListener('submit', async function (event) {
        event.preventDefault();

        const payload = {
            name: nameInput.value.trim(),
            serving_size: servingSizeInput.value,
            serving_measurement: servingMeasurementSelect.value,
            calories: caloriesInput.value,
            protein: proteinInput.value || 0,
            carbs: carbsInput.value || 0,
            sugar: sugarInput.value || 0,
            cost_per_unit: costInput.value || 0,
            grams_per_cup: gramsPerCupInput.value !== '' ? gramsPerCupInput.value : null,
        };

        if (!payload.name) {
            showStatus('Ingredient name is required.', 'error');
            nameInput.focus();
            return;
        }
        if (!payload.serving_size || Number(payload.serving_size) <= 0) {
            showStatus('Serving size must be greater than 0.', 'error');
            servingSizeInput.focus();
            return;
        }
        if (payload.calories === '' || Number(payload.calories) < 0) {
            showStatus('Calories must be 0 or greater.', 'error');
            caloriesInput.focus();
            return;
        }

        const editingId = idInput.value ? Number(idInput.value) : null;
        const url = editingId ? '/api/ingredients/' + editingId : '/api/ingredients';
        const method = editingId ? 'PUT' : 'POST';

        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving...';

        try {
            const data = await apiFetch(url, { method: method, body: payload });
            const saved = data.ingredient;

            if (editingId) {
                const idx = ingredients.findIndex(function (item) {
                    return item.id === editingId;
                });
                if (idx >= 0) {
                    ingredients[idx] = saved;
                } else {
                    ingredients.push(saved);
                }
                showStatus('Updated "' + saved.name + '".', 'success');
            } else {
                ingredients.push(saved);
                showStatus('Added "' + saved.name + '".', 'success');
            }

            sortIngredients();
            renderTable();
            resetForm();
        } catch (err) {
            showStatus(err.message || 'Could not save ingredient.', 'error');
        } finally {
            saveBtn.disabled = false;
            saveBtn.textContent = idInput.value ? 'Update Ingredient' : 'Save Ingredient';
        }
    });

    cancelBtn.addEventListener('click', function () {
        resetForm();
    });

    tbody.addEventListener('click', async function (event) {
        const editBtn = event.target.closest('.edit-ingredient-btn');
        if (editBtn) {
            const ingId = Number(editBtn.getAttribute('data-id'));
            const found = ingredients.find(function (item) {
                return item.id === ingId;
            });
            if (found) {
                loadIngredientIntoForm(found);
            }
            return;
        }

        const deleteBtn = event.target.closest('.delete-ingredient-btn');
        if (deleteBtn) {
            const ingId = Number(deleteBtn.getAttribute('data-id'));
            const found = ingredients.find(function (item) {
                return item.id === ingId;
            });
            const label = found ? '"' + found.name + '"' : 'this ingredient';
            if (!window.confirm('Delete ' + label + '? Any pantry stock linked to it will also be removed.')) {
                return;
            }

            deleteBtn.disabled = true;
            try {
                await apiFetch('/api/ingredients/' + ingId, { method: 'DELETE' });
                ingredients = ingredients.filter(function (item) {
                    return item.id !== ingId;
                });
                if (Number(idInput.value) === ingId) {
                    resetForm();
                }
                renderTable();
                showStatus('Deleted ' + label + '.', 'success');
            } catch (err) {
                deleteBtn.disabled = false;
                showStatus(err.message || 'Could not delete ingredient.', 'error');
            }
        }
    });

    searchInput.addEventListener('input', function () {
        filterText = searchInput.value;
        renderTable();
    });

    sortIngredients();
    renderTable();
})();
