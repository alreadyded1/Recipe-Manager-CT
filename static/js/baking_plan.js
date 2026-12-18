/* Baking Plan & Shopping List client interactions */

(function () {
    'use strict';

    const { apiFetch, escapeHtml } = window.RecipeApp;

    let activePlans = Array.isArray(window.INITIAL_ACTIVE_PLANS) ? window.INITIAL_ACTIVE_PLANS.slice() : [];
    let currentPlanId = null;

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
    const shoppingBody = document.getElementById('shopping-list-body');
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

    function renderPlanDetails(plan) {
        currentPlanId = plan.id;
        activePlanTitle.textContent = plan.name + ' — Shopping List';
        activePlanExpiry.textContent = 'Expires: ' + plan.expires_at + ' UTC';

        printShoppingLink.href = '/baking-plan/' + plan.id + '/print?mode=shopping';
        printRecipesLink.href = '/baking-plan/' + plan.id + '/print?mode=recipes';
        printAllLink.href = '/baking-plan/' + plan.id + '/print?mode=all';

        const shopping = plan.shopping_list || [];
        if (shopping.length === 0) {
            shoppingBody.innerHTML = '<tr><td colspan="5">No ingredients found in selected recipes.</td></tr>';
        } else {
            shoppingBody.innerHTML = shopping
                .map(function (item) {
                    const needed = fmt(item.total_quantity, 2);
                    const have = fmt(item.pantry_quantity, 2);
                    const toBuy = fmt(item.to_buy, 2);
                    const covered = Number(item.to_buy) === 0;

                    const pantryCell = item.unit_mismatch
                        ? have + '<div class="pantry-mismatch-note">' + escapeHtml(item.pantry_note) + '</div>'
                        : have;

                    const toBuyCell = covered
                        ? '<span class="pantry-have-all">&#10003; Have enough</span>'
                        : '<strong class="to-buy-qty">' + toBuy + '</strong>';

                    return (
                        '<tr class="' + (covered ? 'pantry-covered' : '') + '">' +
                            '<td><strong>' + escapeHtml(item.ingredient_name) + '</strong></td>' +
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

        recipesList.innerHTML = '';
        const planRecipes = plan.recipes || [];
        if (planRecipes.length > 0) {
            planRecipes.forEach(function (rec) {
                const card = document.createElement('article');
                card.className = 'baking-plan-recipe';

                const h4 = document.createElement('h4');
                h4.className = 'baking-plan-recipe-title';
                h4.textContent = rec.name;
                card.appendChild(h4);

                const ingHeading = document.createElement('h5');
                ingHeading.textContent = 'Ingredients';
                card.appendChild(ingHeading);

                const ul = document.createElement('ul');
                ul.className = 'baking-plan-ingredients';
                if (rec.ingredients && rec.ingredients.length) {
                    rec.ingredients.forEach(function (ing) {
                        const li = document.createElement('li');
                        li.textContent = Number(ing.quantity) + ' ' + ing.measurement + ' ' + ing.ingredient_name;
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

        shoppingContainer.scrollIntoView({ behavior: 'smooth', block: 'start' });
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

    form.addEventListener('submit', async function (event) {
        event.preventDefault();

        const planName = planNameInput.value.trim();
        if (!planName) {
            showStatus('Please enter a plan name.', 'error');
            planNameInput.focus();
            return;
        }

        const checked = Array.from(
            recipeSelection.querySelectorAll('input[name="selected_recipes"]:checked')
        ).map(function (cb) {
            return Number(cb.value);
        });

        if (checked.length === 0) {
            showStatus('Please select at least one recipe.', 'error');
            return;
        }

        createBtn.disabled = true;
        createBtn.textContent = 'Generating...';

        try {
            const data = await apiFetch('/api/baking-plans', {
                method: 'POST',
                body: { name: planName, recipe_ids: checked },
            });
            renderPlanDetails(data.plan);
            showStatus('Created baking plan "' + data.plan.name + '".', 'success');
            refreshActivePlans();
        } catch (err) {
            showStatus(err.message || 'Could not create baking plan.', 'error');
        } finally {
            createBtn.disabled = false;
            createBtn.textContent = 'Create Plan & Generate Shopping List';
        }
    });

    activePlansTbody.addEventListener('click', async function (event) {
        const loadBtn = event.target.closest('.load-plan-btn');
        if (loadBtn) {
            const pid = Number(loadBtn.getAttribute('data-id'));
            loadBtn.disabled = true;
            try {
                const data = await apiFetch('/api/baking-plans/' + pid);
                renderPlanDetails(data.plan);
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
                if (currentPlanId === pid) {
                    currentPlanId = null;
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
        });
    }

    if (clearAllBtn) {
        clearAllBtn.addEventListener('click', function () {
            recipeSelection.querySelectorAll('input[type="checkbox"]').forEach(function (cb) {
                cb.checked = false;
            });
        });
    }

    renderActivePlans();
})();
