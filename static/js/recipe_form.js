/* Create & Edit Recipe form: live nutrition/cost math and drag-to-reorder steps */

(function () {
    'use strict';

    const { apiFetch } = window.RecipeApp;
    const config = window.RECIPE_FORM_CONFIG || {};
    const existingRecipe = config.recipe || null;
    const allIngredients = Array.isArray(config.ingredients) ? config.ingredients : [];
    const measurements = Array.isArray(config.measurements) ? config.measurements : [];
    const measurementLabels = config.measurementLabels || {};

    const ingredientById = new Map();
    allIngredients.forEach(function (ing) {
        ingredientById.set(String(ing.id), ing);
    });

    const VOLUME_TO_TBSP = { tsp: 1 / 3, tbsp: 1, 'fl oz': 2, cup: 16 };
    const WEIGHT_TO_GRAMS = { grams: 1, lbs: 453.592 };

    const form = document.getElementById('recipe-form');
    const statusBanner = document.getElementById('recipe-form-status');
    const recipeIdInput = document.getElementById('recipe-id');
    const recipeNameInput = document.getElementById('recipe-name');
    const servingsInput = document.getElementById('servings');
    const notesInput = document.getElementById('recipe-notes');
    const ingredientsContainer = document.getElementById('ingredients-container');
    const instructionsContainer = document.getElementById('instructions-container');
    const addIngredientBtn = document.getElementById('add-ingredient');
    const addInstructionBtn = document.getElementById('add-instruction');
    const saveBtn = document.getElementById('save-recipe-btn');

    function showStatus(message, type) {
        statusBanner.textContent = message;
        statusBanner.className = 'message ' + (type || 'info');
        statusBanner.hidden = false;
        statusBanner.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function convertMeasurement(quantity, fromUnit, toUnit, gramsPerCup) {
        if (fromUnit === toUnit) return quantity;
        if (fromUnit === 'whole' || toUnit === 'whole') return quantity;
        if (VOLUME_TO_TBSP[fromUnit] && VOLUME_TO_TBSP[toUnit]) {
            return (quantity * VOLUME_TO_TBSP[fromUnit]) / VOLUME_TO_TBSP[toUnit];
        }
        if (WEIGHT_TO_GRAMS[fromUnit] && WEIGHT_TO_GRAMS[toUnit]) {
            return (quantity * WEIGHT_TO_GRAMS[fromUnit]) / WEIGHT_TO_GRAMS[toUnit];
        }
        const density = Number(gramsPerCup);
        if (Number.isFinite(density) && density > 0) {
            if (VOLUME_TO_TBSP[fromUnit] && WEIGHT_TO_GRAMS[toUnit]) {
                const cups = (quantity * VOLUME_TO_TBSP[fromUnit]) / 16;
                return (cups * density) / WEIGHT_TO_GRAMS[toUnit];
            }
            if (WEIGHT_TO_GRAMS[fromUnit] && VOLUME_TO_TBSP[toUnit]) {
                const grams = quantity * WEIGHT_TO_GRAMS[fromUnit];
                return ((grams / density) * 16) / VOLUME_TO_TBSP[toUnit];
            }
        }
        return quantity;
    }

    function calcRowNutrition(ing, quantity, measurement) {
        if (!ing || !Number.isFinite(quantity) || quantity <= 0 || Number(ing.serving_size) <= 0) {
            return { calories: 0, protein: 0, carbs: 0, sugar: 0, cost: 0 };
        }
        const converted = convertMeasurement(
            quantity,
            measurement,
            ing.serving_measurement,
            ing.grams_per_cup
        );
        const factor = converted / Number(ing.serving_size);
        return {
            calories: Number(ing.calories) * factor,
            protein: Number(ing.protein) * factor,
            carbs: Number(ing.carbs) * factor,
            sugar: Number(ing.sugar) * factor,
            cost: Number(ing.cost_per_unit) * factor,
        };
    }

    function updateTotals() {
        let totalCalories = 0;
        let totalProtein = 0;
        let totalCarbs = 0;
        let totalSugar = 0;
        let totalCost = 0;

        ingredientsContainer.querySelectorAll('.ingredient-row').forEach(function (row) {
            totalCalories += Number(row.dataset.calories || 0);
            totalProtein += Number(row.dataset.protein || 0);
            totalCarbs += Number(row.dataset.carbs || 0);
            totalSugar += Number(row.dataset.sugar || 0);
            totalCost += Number(row.dataset.cost || 0);
        });

        const servings = Math.max(1, parseInt(servingsInput.value, 10) || 1);

        document.getElementById('total-calories').textContent = totalCalories.toFixed(2);
        document.getElementById('calories-per-serving').textContent = (totalCalories / servings).toFixed(2);
        document.getElementById('total-protein').textContent = totalProtein.toFixed(2);
        document.getElementById('protein-per-serving').textContent = (totalProtein / servings).toFixed(2);
        document.getElementById('total-carbs').textContent = totalCarbs.toFixed(2);
        document.getElementById('carbs-per-serving').textContent = (totalCarbs / servings).toFixed(2);
        document.getElementById('total-sugar').textContent = totalSugar.toFixed(2);
        document.getElementById('sugar-per-serving').textContent = (totalSugar / servings).toFixed(2);
        document.getElementById('total-cost').textContent = totalCost.toFixed(2);
        document.getElementById('cost-per-serving').textContent = (totalCost / servings).toFixed(2);
    }

    function refreshRowDisplay(row) {
        const select = row.querySelector('.ingredient-select');
        const qtyInput = row.querySelector('.ingredient-quantity');
        const unitSelect = row.querySelector('.ingredient-measurement');
        const badge = row.querySelector('.calculated-nutrition');

        const ingId = select.value;
        const qty = parseFloat(qtyInput.value);
        const unit = unitSelect.value;

        let stats;
        if (ingId && ingredientById.has(ingId)) {
            stats = calcRowNutrition(ingredientById.get(ingId), Number.isFinite(qty) ? qty : 0, unit);
        } else if (row.dataset.orphanName && !ingId) {
            // Preserve legacy/orphaned imported row values if untouched.
            stats = {
                calories: Number(row.dataset.orphanCalories || 0),
                protein: Number(row.dataset.orphanProtein || 0),
                carbs: Number(row.dataset.orphanCarbs || 0),
                sugar: Number(row.dataset.orphanSugar || 0),
                cost: Number(row.dataset.orphanCost || 0),
            };
        } else {
            stats = { calories: 0, protein: 0, carbs: 0, sugar: 0, cost: 0 };
        }

        row.dataset.calories = String(stats.calories);
        row.dataset.protein = String(stats.protein);
        row.dataset.carbs = String(stats.carbs);
        row.dataset.sugar = String(stats.sugar);
        row.dataset.cost = String(stats.cost);

        badge.textContent =
            stats.calories.toFixed(1) + ' cal, ' +
            stats.protein.toFixed(1) + 'g protein, ' +
            stats.carbs.toFixed(1) + 'g carbs, ' +
            stats.sugar.toFixed(1) + 'g sugar · $' +
            stats.cost.toFixed(2);

        updateTotals();
    }

    function buildIngredientRow(initial) {
        const row = document.createElement('div');
        row.className = 'ingredient-row';

        const select = document.createElement('select');
        select.className = 'ingredient-select';
        select.setAttribute('aria-label', 'Ingredient');

        const defaultOpt = document.createElement('option');
        defaultOpt.value = '';
        defaultOpt.textContent = 'Select Ingredient...';
        select.appendChild(defaultOpt);

        allIngredients.forEach(function (ing) {
            const opt = document.createElement('option');
            opt.value = String(ing.id);
            opt.textContent = ing.name + ' (' + ing.serving_size + ' ' + ing.serving_measurement + ')';
            select.appendChild(opt);
        });

        // Handle orphaned/deleted ingredient preserved from legacy recipe
        if (initial && !initial.ingredient_id && initial.ingredient_name) {
            row.dataset.orphanName = initial.ingredient_name;
            row.dataset.orphanCalories = String(initial.calories || 0);
            row.dataset.orphanProtein = String(initial.protein || 0);
            row.dataset.orphanCarbs = String(initial.carbs || 0);
            row.dataset.orphanSugar = String(initial.sugar || 0);
            row.dataset.orphanCost = String(initial.cost || 0);
            defaultOpt.textContent = initial.ingredient_name + ' (unlinked)';
        }

        const qtyInput = document.createElement('input');
        qtyInput.type = 'number';
        qtyInput.className = 'ingredient-quantity';
        qtyInput.placeholder = 'Qty';
        qtyInput.step = '0.01';
        qtyInput.min = '0';
        qtyInput.required = true;
        qtyInput.setAttribute('aria-label', 'Quantity');

        const unitSelect = document.createElement('select');
        unitSelect.className = 'ingredient-measurement';
        unitSelect.setAttribute('aria-label', 'Measurement');
        measurements.forEach(function (u) {
            const opt = document.createElement('option');
            opt.value = u;
            opt.textContent = measurementLabels[u] || u;
            unitSelect.appendChild(opt);
        });

        const nutritionSpan = document.createElement('span');
        nutritionSpan.className = 'calculated-nutrition';
        nutritionSpan.textContent = '0.0 cal, 0.0g protein, 0.0g carbs, 0.0g sugar · $0.00';

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'btn btn-sm btn-danger remove-ingredient';
        removeBtn.textContent = 'Remove';

        if (initial) {
            if (initial.ingredient_id) {
                select.value = String(initial.ingredient_id);
            }
            if (initial.quantity !== undefined && initial.quantity !== null) {
                qtyInput.value = String(initial.quantity);
            }
            if (initial.measurement) {
                unitSelect.value = initial.measurement;
            }
        }

        select.addEventListener('change', function () {
            const chosen = ingredientById.get(select.value);
            if (chosen && !initial) {
                unitSelect.value = chosen.serving_measurement;
            } else if (chosen && select.value) {
                // Default unit when switching from blank
                if (!qtyInput.value) {
                    unitSelect.value = chosen.serving_measurement;
                }
            }
            refreshRowDisplay(row);
        });
        qtyInput.addEventListener('input', function () {
            refreshRowDisplay(row);
        });
        unitSelect.addEventListener('change', function () {
            refreshRowDisplay(row);
        });
        removeBtn.addEventListener('click', function () {
            if (ingredientsContainer.querySelectorAll('.ingredient-row').length <= 1) {
                showStatus('A recipe must have at least one ingredient.', 'error');
                return;
            }
            row.remove();
            updateTotals();
        });

        row.appendChild(select);
        row.appendChild(qtyInput);
        row.appendChild(unitSelect);
        row.appendChild(nutritionSpan);
        row.appendChild(removeBtn);

        ingredientsContainer.appendChild(row);
        refreshRowDisplay(row);
        return row;
    }

    // ---- Instruction steps + vanilla HTML5 drag-and-drop ----

    let draggedRow = null;

    function updateStepNumbers() {
        const rows = instructionsContainer.querySelectorAll('.instruction-row');
        rows.forEach(function (row, idx) {
            row.querySelector('.step-number').textContent = 'Step ' + (idx + 1) + ':';
        });
    }

    function buildInstructionRow(text) {
        const row = document.createElement('div');
        row.className = 'instruction-row';

        const handle = document.createElement('span');
        handle.className = 'drag-handle';
        handle.title = 'Drag to reorder';
        handle.innerHTML = '&#9776;';

        const stepLabel = document.createElement('span');
        stepLabel.className = 'step-number';

        const textarea = document.createElement('textarea');
        textarea.className = 'instruction-text';
        textarea.placeholder = 'Enter instruction step...';
        textarea.required = true;
        textarea.value = text || '';

        const controls = document.createElement('div');
        controls.className = 'step-controls';

        const upBtn = document.createElement('button');
        upBtn.type = 'button';
        upBtn.className = 'move-step-btn move-step-up';
        upBtn.title = 'Move step up';
        upBtn.innerHTML = '&#9650;';

        const downBtn = document.createElement('button');
        downBtn.type = 'button';
        downBtn.className = 'move-step-btn move-step-down';
        downBtn.title = 'Move step down';
        downBtn.innerHTML = '&#9660;';

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'btn btn-sm btn-danger remove-instruction';
        removeBtn.textContent = 'Remove';

        // Enable dragging only when initiated from the handle so textarea selection works naturally.
        handle.addEventListener('pointerdown', function () {
            row.draggable = true;
        });
        row.addEventListener('pointerup', function () {
            row.draggable = false;
        });

        row.addEventListener('dragstart', function (event) {
            draggedRow = row;
            row.classList.add('dragging');
            if (event.dataTransfer) {
                event.dataTransfer.effectAllowed = 'move';
                event.dataTransfer.setData('text/plain', '');
            }
        });

        row.addEventListener('dragend', function () {
            row.classList.remove('dragging');
            row.draggable = false;
            draggedRow = null;
            updateStepNumbers();
        });

        upBtn.addEventListener('click', function () {
            const prev = row.previousElementSibling;
            if (prev) {
                instructionsContainer.insertBefore(row, prev);
                updateStepNumbers();
            }
        });

        downBtn.addEventListener('click', function () {
            const next = row.nextElementSibling;
            if (next) {
                instructionsContainer.insertBefore(next, row);
                updateStepNumbers();
            }
        });

        removeBtn.addEventListener('click', function () {
            if (instructionsContainer.querySelectorAll('.instruction-row').length <= 1) {
                showStatus('A recipe must have at least one instruction step.', 'error');
                return;
            }
            row.remove();
            updateStepNumbers();
        });

        controls.appendChild(upBtn);
        controls.appendChild(downBtn);
        controls.appendChild(removeBtn);

        row.appendChild(handle);
        row.appendChild(stepLabel);
        row.appendChild(textarea);
        row.appendChild(controls);

        instructionsContainer.appendChild(row);
        updateStepNumbers();
        return row;
    }

    instructionsContainer.addEventListener('dragover', function (event) {
        if (!draggedRow) return;
        event.preventDefault();
        const siblings = Array.from(
            instructionsContainer.querySelectorAll('.instruction-row:not(.dragging)')
        );
        const afterElement = siblings.find(function (el) {
            const rect = el.getBoundingClientRect();
            return event.clientY < rect.top + rect.height / 2;
        });
        if (afterElement) {
            instructionsContainer.insertBefore(draggedRow, afterElement);
        } else {
            instructionsContainer.appendChild(draggedRow);
        }
    });

    addIngredientBtn.addEventListener('click', function () {
        buildIngredientRow(null);
    });

    addInstructionBtn.addEventListener('click', function () {
        const row = buildInstructionRow('');
        row.querySelector('.instruction-text').focus();
    });

    servingsInput.addEventListener('input', updateTotals);

    // ---- Form submission ----

    form.addEventListener('submit', async function (event) {
        event.preventDefault();
        statusBanner.hidden = true;

        const name = recipeNameInput.value.trim();
        const servings = parseInt(servingsInput.value, 10);
        const notes = notesInput.value.trim();

        if (!name) {
            showStatus('Recipe name is required.', 'error');
            recipeNameInput.focus();
            return;
        }
        if (!Number.isInteger(servings) || servings < 1) {
            showStatus('Servings must be a whole number of at least 1.', 'error');
            servingsInput.focus();
            return;
        }

        const ingredientsPayload = [];
        let rowError = null;
        ingredientsContainer.querySelectorAll('.ingredient-row').forEach(function (row, idx) {
            const ingId = row.querySelector('.ingredient-select').value;
            const qty = row.querySelector('.ingredient-quantity').value;
            const unit = row.querySelector('.ingredient-measurement').value;

            if (!ingId && !row.dataset.orphanName) {
                rowError = rowError || 'Ingredient row ' + (idx + 1) + ': please select an ingredient.';
                return;
            }
            if (qty === '' || Number(qty) < 0) {
                rowError = rowError || 'Ingredient row ' + (idx + 1) + ': please enter a valid quantity.';
                return;
            }

            if (ingId) {
                ingredientsPayload.push({
                    ingredient_id: Number(ingId),
                    quantity: Number(qty),
                    measurement: unit,
                });
            } else {
                ingredientsPayload.push({
                    ingredient_id: null,
                    ingredient_name: row.dataset.orphanName,
                    quantity: Number(qty),
                    measurement: unit,
                    calories: Number(row.dataset.orphanCalories || 0),
                    protein: Number(row.dataset.orphanProtein || 0),
                    carbs: Number(row.dataset.orphanCarbs || 0),
                    sugar: Number(row.dataset.orphanSugar || 0),
                    cost: Number(row.dataset.orphanCost || 0),
                });
            }
        });

        if (rowError) {
            showStatus(rowError, 'error');
            return;
        }
        if (ingredientsPayload.length === 0) {
            showStatus('Please add at least one ingredient.', 'error');
            return;
        }

        const instructionsPayload = [];
        instructionsContainer.querySelectorAll('.instruction-text').forEach(function (ta) {
            const text = ta.value.trim();
            if (text) instructionsPayload.push(text);
        });
        if (instructionsPayload.length === 0) {
            showStatus('Please add at least one instruction step.', 'error');
            return;
        }

        const editingId = recipeIdInput.value ? Number(recipeIdInput.value) : null;
        const url = editingId ? '/api/recipes/' + editingId : '/api/recipes';
        const method = editingId ? 'PUT' : 'POST';

        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving...';

        try {
            await apiFetch(url, {
                method: method,
                body: {
                    name: name,
                    servings: servings,
                    notes: notes,
                    ingredients: ingredientsPayload,
                    instructions: instructionsPayload,
                },
            });
            window.location.href = '/recipes';
        } catch (err) {
            showStatus(err.message || 'Could not save recipe.', 'error');
            saveBtn.disabled = false;
            saveBtn.textContent = editingId ? 'Update Recipe' : 'Save Recipe';
        }
    });

    // ---- Initial hydration ----

    if (existingRecipe && Array.isArray(existingRecipe.ingredients) && existingRecipe.ingredients.length > 0) {
        existingRecipe.ingredients.forEach(function (ing) {
            buildIngredientRow(ing);
        });
    } else {
        buildIngredientRow(null);
    }

    if (existingRecipe && Array.isArray(existingRecipe.instructions) && existingRecipe.instructions.length > 0) {
        existingRecipe.instructions.forEach(function (step) {
            buildInstructionRow(step.instruction);
        });
    } else {
        buildInstructionRow('');
    }
})();
