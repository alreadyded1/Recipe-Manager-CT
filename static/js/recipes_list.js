/* My Recipes list, inline viewer, serving scaler, and delete handler */

(function () {
    'use strict';

    const { apiFetch, escapeHtml } = window.RecipeApp;

    let recipes = Array.isArray(window.INITIAL_RECIPES) ? window.INITIAL_RECIPES.slice() : [];
    let filterText = '';
    let activeRecipe = null;

    const statusBanner = document.getElementById('recipes-status');
    const searchInput = document.getElementById('recipe-search');
    const countBadge = document.getElementById('recipes-count');
    const table = document.getElementById('recipes-table');
    const tbody = document.getElementById('recipes-tbody');
    const emptyState = document.getElementById('recipes-empty');

    const detailsCard = document.getElementById('recipe-details');
    const detailName = document.getElementById('detail-recipe-name');
    const detailEditLink = document.getElementById('detail-edit-link');
    const detailPrintLink = document.getElementById('detail-print-link');
    const closeDetailsBtn = document.getElementById('close-details');
    const decreaseBtn = document.getElementById('decrease-servings');
    const increaseBtn = document.getElementById('increase-servings');
    const resetServingsBtn = document.getElementById('reset-servings');
    const markBakedBtn = document.getElementById('mark-recipe-baked');
    const bakeResultBox = document.getElementById('recipe-bake-result');
    const scaledServingsInput = document.getElementById('scaled-servings');
    const originalServingsDisplay = document.getElementById('original-servings-display');

    const detailTotalCost = document.getElementById('detail-total-cost');
    const detailCostServing = document.getElementById('detail-cost-serving');
    const detailTotalCalories = document.getElementById('detail-total-calories');
    const detailCaloriesServing = document.getElementById('detail-calories-serving');
    const detailProteinServing = document.getElementById('detail-protein-serving');
    const detailCarbsServing = document.getElementById('detail-carbs-serving');
    const detailSugarServing = document.getElementById('detail-sugar-serving');
    const detailNotesSection = document.getElementById('detail-notes-section');
    const detailNotes = document.getElementById('detail-notes');
    const detailIngredients = document.getElementById('detail-ingredients');
    const detailInstructions = document.getElementById('detail-instructions');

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

    function fmt(num, decimals) {
        const n = Number(num);
        return Number.isFinite(n) ? n.toFixed(decimals) : (0).toFixed(decimals);
    }

    function renderTable() {
        const query = filterText.trim().toLowerCase();
        const visible = query
            ? recipes.filter(function (r) {
                  return r.name.toLowerCase().includes(query);
              })
            : recipes;

        countBadge.textContent = query
            ? '(' + visible.length + ' of ' + recipes.length + ')'
            : '(' + recipes.length + ')';

        if (visible.length === 0) {
            table.hidden = true;
            emptyState.hidden = false;
            emptyState.textContent = query
                ? 'No recipes match "' + filterText.trim() + '".'
                : "You haven't created any recipes yet. Click + New Recipe to add your first one!";
            tbody.innerHTML = '';
            return;
        }

        table.hidden = false;
        emptyState.hidden = true;

        tbody.innerHTML = visible
            .map(function (r) {
                return (
                    '<tr data-id="' + r.id + '">' +
                        '<td><strong>' + escapeHtml(r.name) + '</strong></td>' +
                        '<td>' + escapeHtml(r.servings) + '</td>' +
                        '<td>' + fmt(r.calories_per_serving, 2) + '</td>' +
                        '<td>$' + fmt(r.cost_per_serving, 2) + '</td>' +
                        '<td class="actions-cell">' +
                            '<button type="button" class="btn btn-sm btn-success view-recipe-btn" data-id="' + r.id + '">View</button>' +
                            '<a href="/recipes/' + r.id + '/edit" class="btn btn-sm btn-primary btn-link">Edit</a>' +
                            '<a href="/recipes/' + r.id + '/print" target="_blank" rel="noopener" class="btn btn-sm btn-purple btn-link">Print</a>' +
                            '<button type="button" class="btn btn-sm btn-danger delete-recipe-btn" data-id="' + r.id + '">Delete</button>' +
                        '</td>' +
                    '</tr>'
                );
            })
            .join('');
    }

    function renderDetails(recipe, scaledServings) {
        const original = Number(recipe.servings) || 1;
        const factor = scaledServings / original;

        detailName.textContent = recipe.name;
        detailEditLink.href = '/recipes/' + recipe.id + '/edit';
        detailPrintLink.href =
            scaledServings === original
                ? '/recipes/' + recipe.id + '/print'
                : '/recipes/' + recipe.id + '/print?servings=' + scaledServings;

        scaledServingsInput.value = String(scaledServings);
        originalServingsDisplay.textContent = String(original);
        resetServingsBtn.hidden = scaledServings === original;
        if (markBakedBtn) {
            markBakedBtn.textContent = 'Mark as Baked (' + scaledServings + ' srv)';
        }

        detailTotalCost.textContent = fmt(Number(recipe.total_cost) * factor, 2);
        detailCostServing.textContent = fmt(recipe.cost_per_serving, 2);
        detailTotalCalories.textContent = fmt(Number(recipe.total_calories) * factor, 2);
        detailCaloriesServing.textContent = fmt(recipe.calories_per_serving, 2);
        detailProteinServing.textContent = fmt(recipe.protein_per_serving, 1);
        detailCarbsServing.textContent = fmt(recipe.carbs_per_serving, 1);
        detailSugarServing.textContent = fmt(recipe.sugar_per_serving, 1);

        if (recipe.notes && recipe.notes.trim() !== '') {
            detailNotes.textContent = recipe.notes;
            detailNotesSection.hidden = false;
        } else {
            detailNotesSection.hidden = true;
        }

        detailIngredients.innerHTML = '';
        if (recipe.ingredients && recipe.ingredients.length > 0) {
            recipe.ingredients.forEach(function (ing) {
                const li = document.createElement('li');
                const scaledQty = fmt(Number(ing.quantity) * factor, 2);
                li.textContent = scaledQty + ' ' + ing.measurement + ' ' + ing.ingredient_name;
                detailIngredients.appendChild(li);
            });
        } else {
            const li = document.createElement('li');
            li.textContent = 'No ingredients listed.';
            detailIngredients.appendChild(li);
        }

        detailInstructions.innerHTML = '';
        if (recipe.instructions && recipe.instructions.length > 0) {
            recipe.instructions.forEach(function (step) {
                const li = document.createElement('li');
                li.textContent = step.instruction;
                detailInstructions.appendChild(li);
            });
        } else {
            const li = document.createElement('li');
            li.textContent = 'No instructions listed.';
            detailInstructions.appendChild(li);
        }
    }

    tbody.addEventListener('click', async function (event) {
        const viewBtn = event.target.closest('.view-recipe-btn');
        if (viewBtn) {
            const recipeId = Number(viewBtn.getAttribute('data-id'));
            viewBtn.disabled = true;
            try {
                const data = await apiFetch('/api/recipes/' + recipeId);
                activeRecipe = data.recipe;
                if (bakeResultBox) bakeResultBox.hidden = true;
                renderDetails(activeRecipe, Number(activeRecipe.servings) || 1);
                detailsCard.hidden = false;
                detailsCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
            } catch (err) {
                showStatus(err.message || 'Could not load recipe.', 'error');
            } finally {
                viewBtn.disabled = false;
            }
            return;
        }

        const deleteBtn = event.target.closest('.delete-recipe-btn');
        if (deleteBtn) {
            const recipeId = Number(deleteBtn.getAttribute('data-id'));
            const found = recipes.find(function (r) {
                return r.id === recipeId;
            });
            const label = found ? '"' + found.name + '"' : 'this recipe';
            if (!window.confirm('Are you sure you want to delete ' + label + '?')) {
                return;
            }
            deleteBtn.disabled = true;
            try {
                await apiFetch('/api/recipes/' + recipeId, { method: 'DELETE' });
                recipes = recipes.filter(function (r) {
                    return r.id !== recipeId;
                });
                if (activeRecipe && activeRecipe.id === recipeId) {
                    activeRecipe = null;
                    detailsCard.hidden = true;
                }
                renderTable();
                showStatus('Deleted ' + label + '.', 'success');
            } catch (err) {
                deleteBtn.disabled = false;
                showStatus(err.message || 'Could not delete recipe.', 'error');
            }
        }
    });

    increaseBtn.addEventListener('click', function () {
        if (!activeRecipe) return;
        const next = (parseInt(scaledServingsInput.value, 10) || 1) + 1;
        renderDetails(activeRecipe, next);
    });

    decreaseBtn.addEventListener('click', function () {
        if (!activeRecipe) return;
        const current = parseInt(scaledServingsInput.value, 10) || 1;
        if (current > 1) {
            renderDetails(activeRecipe, current - 1);
        }
    });

    resetServingsBtn.addEventListener('click', function () {
        if (!activeRecipe) return;
        renderDetails(activeRecipe, Number(activeRecipe.servings) || 1);
    });

    closeDetailsBtn.addEventListener('click', function () {
        detailsCard.hidden = true;
        if (bakeResultBox) bakeResultBox.hidden = true;
        activeRecipe = null;
    });

    if (markBakedBtn) {
        markBakedBtn.addEventListener('click', async function () {
            if (!activeRecipe) return;
            const targetServings = parseInt(scaledServingsInput.value, 10) || Number(activeRecipe.servings) || 1;
            if (!window.confirm('Deduct ingredients for "' + activeRecipe.name + '" (' + targetServings + ' servings) from your pantry?')) {
                return;
            }
            markBakedBtn.disabled = true;
            markBakedBtn.textContent = 'Updating Pantry...';
            try {
                const data = await apiFetch('/api/recipes/' + activeRecipe.id + '/bake', {
                    method: 'POST',
                    body: { servings: targetServings },
                });
                const res = data.result || {};
                const parts = [];
                if (res.deducted && res.deducted.length) {
                    parts.push(
                        '<strong>Deducted from pantry:</strong> ' +
                        res.deducted.map(function (d) {
                            return escapeHtml(d.ingredient_name) + ' (&minus;' + d.deducted + ' ' + escapeHtml(d.measurement) + ', ' + d.remaining + ' left)';
                        }).join(', ')
                    );
                } else {
                    parts.push('<strong>No matching pantry items were deducted.</strong>');
                }
                if (res.low_stock_alerts && res.low_stock_alerts.length) {
                    parts.push(
                        '<div class="bake-alert-low"><strong>Low / Empty Stock:</strong> ' +
                        res.low_stock_alerts.map(function (a) {
                            return escapeHtml(a.ingredient_name) + ' (' + a.remaining + ' ' + escapeHtml(a.measurement) + ' left)';
                        }).join(', ') +
                        '</div>'
                    );
                }
                if (res.unit_mismatches && res.unit_mismatches.length) {
                    parts.push(
                        '<div class="bake-alert-warn"><strong>Skipped (unit mismatch — add g/cup to convert):</strong> ' +
                        res.unit_mismatches.map(function (m) {
                            return escapeHtml(m.ingredient_name) + ' (' + escapeHtml(m.used) + ' vs pantry ' + escapeHtml(m.pantry_unit) + ')';
                        }).join(', ') +
                        '</div>'
                    );
                }
                if (res.not_in_pantry && res.not_in_pantry.length) {
                    parts.push(
                        '<div class="bake-alert-muted">Not tracked in pantry: ' +
                        res.not_in_pantry.map(escapeHtml).join(', ') +
                        '</div>'
                    );
                }
                bakeResultBox.innerHTML = parts.join('');
                bakeResultBox.hidden = false;
                showStatus('Marked "' + activeRecipe.name + '" as baked and updated pantry.', 'success');
            } catch (err) {
                showStatus(err.message || 'Could not deduct pantry stock.', 'error');
            } finally {
                markBakedBtn.disabled = false;
                if (activeRecipe) {
                    const srv = parseInt(scaledServingsInput.value, 10) || Number(activeRecipe.servings) || 1;
                    markBakedBtn.textContent = 'Mark as Baked (' + srv + ' srv)';
                }
            }
        });
    }

    searchInput.addEventListener('input', function () {
        filterText = searchInput.value;
        renderTable();
    });

    renderTable();
})();
