/* Baking Plan, Batch Multipliers, Interactive Shopping Checklist, Restock & Bake Deduction */

(function () {
    'use strict';

    const { apiFetch, escapeHtml } = window.RecipeApp;

    let activePlans = Array.isArray(window.INITIAL_ACTIVE_PLANS) ? window.INITIAL_ACTIVE_PLANS.slice() : [];
    let currentPlan = null;

    const statusBanner = document.getElementById('baking-plan-status');
    const form = document.getElementById('baking-plan-form');
    const planNameInput = document.getElementById('plan-name');
    const createBtn = document.getElementById('create-plan-btn');
    const filterInput = document.getElementById('plan-recipe-filter');
    const selectAllBtn = document.getElementById('select-all-recipes');
    const clearAllBtn = document.getElementById('clear-all-recipes');
    const recipeSelection = document.getElementById('recipe-selection');

    const activePlansSection = document.getElementById('active-plans-section');
    const activePlansTbody = document.getElementById('active-plans-tbody');

    const shoppingContainer = document.getElementById('shopping-list-container');
    const activePlanTitle = document.getElementById('active-plan-title');
    const activePlanExpiry = document.getElementById('active-plan-expiry');
    const actionResultBox = document.getElementById('plan-action-result');
    const shoppingBody = document.getElementById('shopping-list-body');
    const restockBtn = document.getElementById('restock-checked-btn');
    const bakePlanBtn = document.getElementById('bake-plan-btn');
    const printShoppingLink = document.getElementById('print-shopping-list');
    const printRecipesLink = document.getElementById('print-recipes-only');
    const printAllLink = document.getElementById('print-all');

    const recipesSection = document.getElementById('baking-plan-recipes');
    const recipesList = document.getElementById('baking-plan-recipes-list');

    let statusTimer = null;

    function showStatus(message, type) {
        statusBanner.textContent = message;
        statusBanner.className = 'message ' + (type || 'info');
        statusBanner.hidden = false;
        clearTimeout(statusTimer);
        if (type === 'success' || type === 'info') {
            statusTimer = setTimeout(function () {
                statusBanner.hidden = true;
            }, 4500);
        }
    }

    function fmt(val, decimals) {
        const n = Number(val);
        return Number.isFinite(n) ? n.toFixed(decimals) : (0).toFixed(decimals);
    }

    function syncMultiplierStates() {
        recipeSelection.querySelectorAll('.recipe-checkbox-card').forEach(function (card) {
            const cb = card.querySelector('input[name="selected_recipes"]');
            const sel = card.querySelector('.batch-multiplier-select');
            if (cb && sel) {
                sel.disabled = !cb.checked;
                card.classList.toggle('selected', cb.checked);
            }
        });
    }

    function updateRestockButton() {
        if (!restockBtn || !currentPlan) return;
        const eligible = (currentPlan.shopping_list || []).filter(function (item) {
            return item.checked && !item.restocked && Number(item.to_buy) > 0;
        });
        restockBtn.textContent = 'Add Checked to Pantry (' + eligible.length + ')';
        restockBtn.disabled = eligible.length === 0;
    }

    function renderActivePlans() {
        if (!activePlans.length) {
            activePlansSection.hidden = true;
            activePlansTbody.innerHTML = '';
            return;
        }
        activePlansSection.hidden = false;
        activePlansTbody.innerHTML = activePlans
            .map(function (p) {
                const names = Array.isArray(p.recipe_names) && p.recipe_names.length
                    ? p.recipe_names.join(', ')
                    : p.recipe_count + ' recipe(s)';
                return (
                    '<tr data-id="' + p.id + '">' +
                        '<td><strong>' + escapeHtml(p.name) + '</strong></td>' +
                        '<td>' + escapeHtml(names) + '</td>' +
                        '<td>' + escapeHtml(p.expires_at) + '</td>' +
                        '<td class="actions-cell">' +
                            '<button type="button" class="btn btn-sm btn-success load-plan-btn" data-id="' + p.id + '">View Plan</button>' +
                            '<a href="/baking-plan/' + p.id + '/print?mode=all" target="_blank" rel="noopener" class="btn btn-sm btn-purple btn-link">Print All</a>' +
                            '<button type="button" class="btn btn-sm btn-danger delete-plan-btn" data-id="' + p.id + '">Delete</button>' +
                        '</td>' +
                    '</tr>'
                );
            })
            .join('');
    }

    function renderPlanDetails(plan, keepResultBox) {
        currentPlan = plan;
        if (!keepResultBox && actionResultBox) {
            actionResultBox.hidden = true;
        }

        activePlanTitle.textContent = plan.name + ' — Shopping List';
        activePlanExpiry.textContent = 'Expires: ' + plan.expires_at + ' UTC';

        printShoppingLink.href = '/baking-plan/' + plan.id + '/print?mode=shopping';
        printRecipesLink.href = '/baking-plan/' + plan.id + '/print?mode=recipes';
        printAllLink.href = '/baking-plan/' + plan.id + '/print?mode=all';

        const shopping = plan.shopping_list || [];
        if (shopping.length === 0) {
            shoppingBody.innerHTML = '<tr><td colspan="6">No ingredients found in selected recipes.</td></tr>';
        } else {
            shoppingBody.innerHTML = shopping
                .map(function (item) {
                    const needed = fmt(item.total_quantity, 2);
                    const have = fmt(item.pantry_quantity, 2);
                    const toBuy = fmt(item.to_buy, 2);
                    const covered = Number(item.to_buy) === 0;
                    const checked = Boolean(item.checked);
                    const restocked = Boolean(item.restocked);

                    const rowClasses = [];
                    if (covered) rowClasses.push('pantry-covered');
                    if (checked && !covered) rowClasses.push('shopping-item-checked');

                    const pantryCell = item.unit_mismatch
                        ? have + '<div class="pantry-mismatch-note">' + escapeHtml(item.pantry_note) + '</div>'
                        : have;

                    let toBuyCell;
                    if (covered) {
                        toBuyCell = '<span class="pantry-have-all">&#10003; Have enough</span>';
                    } else if (restocked) {
                        toBuyCell = '<span class="pantry-have-all">&#10003; Restocked</span>';
                    } else {
                        toBuyCell = '<strong class="to-buy-qty">' + toBuy + '</strong>';
                    }

                    const checkCell = covered
                        ? '<span class="pantry-have-all" title="Already in pantry">&#10003;</span>'
                        : '<input type="checkbox" class="shopping-check-input" data-item-key="' +
                          escapeHtml(item.item_key) + '"' +
                          (checked ? ' checked' : '') +
                          (restocked ? ' disabled title="Already restocked to pantry"' : '') +
                          '>';

                    return (
                        '<tr class="' + rowClasses.join(' ') + '">' +
                            '<td style="text-align:center;">' + checkCell + '</td>' +
                            '<td class="shopping-ing-name"><strong>' + escapeHtml(item.ingredient_name) + '</strong></td>' +
                            '<td>' + needed + '</td>' +
                            '<td>' + pantryCell + '</td>' +
                            '<td>' + toBuyCell + '</td>' +
                            '<td>' + escapeHtml(item.measurement) + '</td>' +
                        '</tr>'
                    );
                })
                .join('');
        }
        shoppingContainer.hidden = false;
        updateRestockButton();

        recipesList.innerHTML = '';
        const planRecipes = plan.recipes || [];
        if (planRecipes.length > 0) {
            planRecipes.forEach(function (rec) {
                const card = document.createElement('article');
                card.className = 'baking-plan-recipe';

                const h4 = document.createElement('h4');
                h4.className = 'baking-plan-recipe-title';
                h4.textContent = rec.name;
                if (Number(rec.multiplier) && Number(rec.multiplier) !== 1) {
                    const badge = document.createElement('span');
                    badge.className = 'batch-badge';
                    badge.textContent = rec.multiplier + '× Batch (' + rec.scaled_servings + ' srv)';
                    h4.appendChild(badge);
                }
                card.appendChild(h4);

                const ingHeading = document.createElement('h5');
                ingHeading.textContent = 'Ingredients';
                card.appendChild(ingHeading);

                const ul = document.createElement('ul');
                ul.className = 'baking-plan-ingredients';
                const ings = rec.scaled_ingredients || rec.ingredients || [];
                if (ings.length) {
                    ings.forEach(function (ing) {
                        const li = document.createElement('li');
                        const q = ing.scaled_quantity !== undefined ? Number(ing.scaled_quantity) : Number(ing.quantity);
                        li.textContent = q + ' ' + ing.measurement + ' ' + ing.ingredient_name;
                        ul.appendChild(li);
                    });
                } else {
                    const li = document.createElement('li');
                    li.textContent = 'No ingredients listed.';
                    ul.appendChild(li);
                }
                card.appendChild(ul);

                const stepHeading = document.createElement('h5');
                stepHeading.textContent = 'Instructions';
                card.appendChild(stepHeading);

                const ol = document.createElement('ol');
                ol.className = 'baking-plan-instructions';
                if (rec.instructions && rec.instructions.length) {
                    rec.instructions.forEach(function (step) {
                        const li = document.createElement('li');
                        li.textContent = step.instruction;
                        ol.appendChild(li);
                    });
                } else {
                    const li = document.createElement('li');
                    li.textContent = 'No instructions listed.';
                    ol.appendChild(li);
                }
                card.appendChild(ol);

                recipesList.appendChild(card);
            });
            recipesSection.hidden = false;
        } else {
            recipesSection.hidden = true;
        }

        if (!keepResultBox) {
            shoppingContainer.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    }

    async function refreshActivePlans() {
        try {
            const data = await apiFetch('/api/baking-plans');
            activePlans = data.plans || [];
            renderActivePlans();
        } catch (err) {
            // Non-fatal
        }
    }

    recipeSelection.addEventListener('change', function (event) {
        if (event.target.matches('input[name="selected_recipes"]')) {
            syncMultiplierStates();
        }
    });

    form.addEventListener('submit', async function (event) {
        event.preventDefault();

        const planName = planNameInput.value.trim();
        if (!planName) {
            showStatus('Please enter a plan name.', 'error');
            planNameInput.focus();
            return;
        }

        const selectedRecipes = [];
        recipeSelection.querySelectorAll('.recipe-checkbox-card').forEach(function (card) {
            const cb = card.querySelector('input[name="selected_recipes"]');
            const sel = card.querySelector('.batch-multiplier-select');
            if (cb && cb.checked) {
                selectedRecipes.push({
                    recipe_id: Number(cb.value),
                    multiplier: sel ? Number(sel.value) || 1 : 1,
                });
            }
        });

        if (selectedRecipes.length === 0) {
            showStatus('Please select at least one recipe.', 'error');
            return;
        }

        createBtn.disabled = true;
        createBtn.textContent = 'Generating...';

        try {
            const data = await apiFetch('/api/baking-plans', {
                method: 'POST',
                body: { name: planName, recipes: selectedRecipes },
            });
            renderPlanDetails(data.plan, false);
            showStatus('Created baking plan "' + data.plan.name + '".', 'success');
            refreshActivePlans();
        } catch (err) {
            showStatus(err.message || 'Could not create baking plan.', 'error');
        } finally {
            createBtn.disabled = false;
            createBtn.textContent = 'Create Plan & Generate Shopping List';
        }
    });

    shoppingBody.addEventListener('change', async function (event) {
        const cb = event.target.closest('.shopping-check-input');
        if (!cb || !currentPlan) return;
        const itemKey = cb.getAttribute('data-item-key');
        const isChecked = cb.checked;
        const tr = cb.closest('tr');
        if (tr) tr.classList.toggle('shopping-item-checked', isChecked);

        // Optimistically update local plan state
        const target = (currentPlan.shopping_list || []).find(function (i) {
            return i.item_key === itemKey;
        });
        if (target) target.checked = isChecked;
        updateRestockButton();

        try {
            await apiFetch('/api/baking-plans/' + currentPlan.id + '/items/check', {
                method: 'PATCH',
                body: { item_key: itemKey, checked: isChecked },
            });
        } catch (err) {
            // Revert on failure
            cb.checked = !isChecked;
            if (tr) tr.classList.toggle('shopping-item-checked', !isChecked);
            if (target) target.checked = !isChecked;
            updateRestockButton();
            showStatus(err.message || 'Could not save checkbox state.', 'error');
        }
    });

    if (restockBtn) {
        restockBtn.addEventListener('click', async function () {
            if (!currentPlan) return;
            if (!window.confirm('Add all checked shopping list items into your Pantry Stock?')) {
                return;
            }
            restockBtn.disabled = true;
            restockBtn.textContent = 'Restocking...';
            try {
                const data = await apiFetch('/api/baking-plans/' + currentPlan.id + '/restock', {
                    method: 'POST',
                    body: {},
                });
                const parts = [];
                if (data.restocked && data.restocked.length) {
                    parts.push(
                        '<strong>Added to Pantry:</strong> ' +
                        data.restocked.map(function (r) {
                            return escapeHtml(r.ingredient_name) + ' (+' + r.added + ' ' + escapeHtml(r.measurement) + ', now ' + r.new_quantity + ')';
                        }).join(', ')
                    );
                } else {
                    parts.push('<strong>No checked items needed restocking.</strong>');
                }
                if (data.warnings && data.warnings.length) {
                    parts.push(
                        '<div class="bake-alert-warn"><strong>Notes:</strong> ' +
                        data.warnings.map(escapeHtml).join(' | ') +
                        '</div>'
                    );
                }
                actionResultBox.innerHTML = parts.join('');
                actionResultBox.hidden = false;
                if (data.plan) {
                    renderPlanDetails(data.plan, true);
                }
                showStatus('Checked items added to your pantry!', 'success');
            } catch (err) {
                showStatus(err.message || 'Could not restock pantry.', 'error');
                updateRestockButton();
            }
        });
    }

    if (bakePlanBtn) {
        bakePlanBtn.addEventListener('click', async function () {
            if (!currentPlan) return;
            if (!window.confirm('Mark "' + currentPlan.name + '" as baked and deduct all scaled ingredients from your pantry?')) {
                return;
            }
            bakePlanBtn.disabled = true;
            bakePlanBtn.textContent = 'Updating Pantry...';
            try {
                const data = await apiFetch('/api/baking-plans/' + currentPlan.id + '/bake', {
                    method: 'POST',
                    body: {},
                });
                const res = data.result || {};
                const parts = [];
                if (res.deducted && res.deducted.length) {
                    parts.push(
                        '<strong>Deducted from Pantry:</strong> ' +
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
                actionResultBox.innerHTML = parts.join('');
                actionResultBox.hidden = false;
                if (data.plan) {
                    renderPlanDetails(data.plan, true);
                }
                showStatus('Marked "' + currentPlan.name + '" as baked and updated pantry.', 'success');
            } catch (err) {
                showStatus(err.message || 'Could not deduct pantry stock.', 'error');
            } finally {
                bakePlanBtn.disabled = false;
                bakePlanBtn.textContent = 'Mark Plan as Baked';
            }
        });
    }

    activePlansTbody.addEventListener('click', async function (event) {
        const loadBtn = event.target.closest('.load-plan-btn');
        if (loadBtn) {
            const pid = Number(loadBtn.getAttribute('data-id'));
            loadBtn.disabled = true;
            try {
                const data = await apiFetch('/api/baking-plans/' + pid);
                renderPlanDetails(data.plan, false);
            } catch (err) {
                showStatus(err.message || 'Could not load baking plan.', 'error');
                refreshActivePlans();
            } finally {
                loadBtn.disabled = false;
            }
            return;
        }

        const delBtn = event.target.closest('.delete-plan-btn');
        if (delBtn) {
            const pid = Number(delBtn.getAttribute('data-id'));
            if (!window.confirm('Delete this baking plan?')) return;
            delBtn.disabled = true;
            try {
                await apiFetch('/api/baking-plans/' + pid, { method: 'DELETE' });
                activePlans = activePlans.filter(function (p) {
                    return p.id !== pid;
                });
                if (currentPlan && currentPlan.id === pid) {
                    currentPlan = null;
                    shoppingContainer.hidden = true;
                    recipesSection.hidden = true;
                }
                renderActivePlans();
                showStatus('Baking plan deleted.', 'success');
            } catch (err) {
                delBtn.disabled = false;
                showStatus(err.message || 'Could not delete baking plan.', 'error');
            }
        }
    });

    if (filterInput) {
        filterInput.addEventListener('input', function () {
            const q = filterInput.value.trim().toLowerCase();
            recipeSelection.querySelectorAll('.recipe-checkbox-card').forEach(function (card) {
                const name = card.getAttribute('data-recipe-name') || '';
                card.hidden = Boolean(q && !name.includes(q));
            });
        });
    }

    if (selectAllBtn) {
        selectAllBtn.addEventListener('click', function () {
            recipeSelection.querySelectorAll('.recipe-checkbox-card:not([hidden]) input[type="checkbox"]').forEach(function (cb) {
                cb.checked = true;
            });
            syncMultiplierStates();
        });
    }

    if (clearAllBtn) {
        clearAllBtn.addEventListener('click', function () {
            recipeSelection.querySelectorAll('input[type="checkbox"]').forEach(function (cb) {
                cb.checked = false;
            });
            syncMultiplierStates();
        });
    }

    syncMultiplierStates();
    renderActivePlans();
})();
