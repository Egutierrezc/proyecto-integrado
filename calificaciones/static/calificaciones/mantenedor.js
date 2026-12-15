document.addEventListener('DOMContentLoaded', () => {
    const dialogs = document.querySelectorAll('dialog');
    const basicDialog = document.getElementById('basic-dialog');
    const factorDialog = document.getElementById('factor-dialog');
    const deleteDialog = document.getElementById('delete-dialog');

    const basicForm = document.getElementById('basic-form');
    const qualificationForm = document.getElementById('qualification-form');
    const deleteForm = document.getElementById('delete-form');

    const basicTitle = document.getElementById('basic-title');
    const basicSubtitle = document.getElementById('basic-subtitle');
    const entryStatus = document.getElementById('entry-status');
    const selectionStatus = document.getElementById('selection-status');
    const deleteStatus = document.getElementById('delete-status');
    const deleteTargetLabel = document.getElementById('delete-target-label');

    const entryModeInput = qualificationForm.querySelector('[name="entry_mode"]');
    const calculationConfirmedInput = qualificationForm.querySelector(
        '[name="calculation_confirmed"]',
    );
    const saveButton = qualificationForm.querySelector(
        '[data-save-qualification]',
    );
    const amountInputs = Array.from(
        qualificationForm.querySelectorAll('[data-amount-input]'),
    );
    const calculatedPreview = qualificationForm.querySelector(
        '[data-calculated-preview]',
    );
    const denominatorResult = qualificationForm.querySelector(
        '[data-denominator-result]',
    );
    const factorResults = qualificationForm.querySelectorAll(
        '[data-factor-result]',
    );

    const btnCreate = document.querySelector('[data-action="create"]');
    const btnEdit = document.querySelector('[data-action="edit"]');
    const btnDelete = document.querySelector('[data-action="delete"]');
    const btnCopy = document.querySelector('[data-action="copy"]');

    let calculationIsCurrent = false;
    let selectedRow = null;
    let currentFormMode = 'create'; // 'create' | 'edit' | 'copy'
    let loadedDetail = null;

    const getCsrfToken = () =>
        qualificationForm.querySelector('[name="csrfmiddlewaretoken"]').value;

    const updateToolbarState = () => {
        const hasSelection = Boolean(selectedRow);
        const isLocal = selectedRow?.dataset.isLocal === 'true';

        btnEdit.disabled = !hasSelection;
        btnCopy.disabled = !hasSelection;
        btnDelete.disabled = !hasSelection || !isLocal;

        if (!hasSelection) {
            selectionStatus.textContent =
                'Selecciona una fila para habilitar Modificar, Eliminar o Copiar';
        } else if (!isLocal) {
            selectionStatus.textContent = `Seleccionado: ${selectedRow.dataset.label} (Registro Bolsa/Sistema: al modificar se creará copia local)`;
        } else {
            selectionStatus.textContent = `Seleccionado: ${selectedRow.dataset.label}`;
        }
    };

    document.querySelectorAll('.selectable-row').forEach((row) => {
        const toggleRow = () => {
            if (selectedRow === row) {
                row.classList.remove('is-selected');
                selectedRow = null;
            } else {
                selectedRow?.classList.remove('is-selected');
                row.classList.add('is-selected');
                selectedRow = row;
            }
            updateToolbarState();
        };

        row.addEventListener('click', toggleRow);
        row.addEventListener('keydown', (event) => {
            if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                toggleRow();
            }
        });
    });

    const updateSaveButton = () => {
        const needsCalculation =
            entryModeInput.value === 'amounts' && !calculationIsCurrent;
        amountInputs.forEach((input) => {
            input.required = entryModeInput.value === 'amounts';
        });
        saveButton.disabled = needsCalculation;
        if (needsCalculation) {
            saveButton.textContent = 'Calcula antes de grabar';
        } else {
            saveButton.textContent =
                currentFormMode === 'edit' ? 'Guardar cambios' : 'Grabar';
        }
    };

    const clearCalculatedPreview = () => {
        calculatedPreview.hidden = true;
        calculatedPreview.open = false;
        denominatorResult.textContent = '—';
        factorResults.forEach((result) => {
            result.textContent = '—';
        });
    };

    const invalidateCalculation = ({ clearFactors = false } = {}) => {
        calculationIsCurrent = false;
        calculationConfirmedInput.value = '';
        clearCalculatedPreview();
        if (clearFactors) {
            qualificationForm
                .querySelectorAll('[name^="factor_"]')
                .forEach((input) => {
                    if (/^factor_(?:[89]|[12]\d|3[0-3])$/.test(input.name)) {
                        input.value = '';
                    }
                });
        }
        updateSaveButton();
    };

    const resetEntry = () => {
        basicForm.reset();
        qualificationForm.reset();
        loadedDetail = null;
        calculationIsCurrent = false;
        qualificationForm.querySelectorAll('[aria-invalid]').forEach((input) => {
            input.removeAttribute('aria-invalid');
        });
        qualificationForm.querySelector('[data-tab="amounts"]').click();
        entryStatus.textContent = '';
    };

    const fillFormFromDetail = (data, { isCopy = false } = {}) => {
        loadedDetail = data;
        basicForm.querySelector('[name="market"]').value = data.market;
        basicForm.querySelector('[name="instrument"]').value = data.instrument;
        basicForm.querySelector('[name="description"]').value = data.description;
        basicForm.querySelector('[name="payment_date"]').value = data.payment_date;
        basicForm.querySelector('[name="event_sequence"]').value = isCopy
            ? Number(data.event_sequence) + 1
            : data.event_sequence;
        basicForm.querySelector('[name="tipo_sociedad"]').value =
            data.tipo_sociedad || 'A';
        basicForm.querySelector('[name="dividend_number"]').value =
            data.dividend_number ?? 0;
        basicForm.querySelector('[name="historical_value"]').value =
            data.historical_value || '';
        basicForm.querySelector('[name="exercise"]').value = data.exercise;
        basicForm.querySelector('[name="update_factor"]').value =
            data.update_factor || '0';
        basicForm.querySelector('[name="isfut_isift"]').checked = Boolean(
            data.isfut_isift,
        );

        for (const [num, val] of Object.entries(data.amounts || {})) {
            const input = qualificationForm.querySelector(`[name="amount_${num}"]`);
            if (input) input.value = val;
        }
        for (const [num, val] of Object.entries(data.factors || {})) {
            const input = qualificationForm.querySelector(`[name="factor_${num}"]`);
            if (input) input.value = val;
        }
    };

    const openCreateModal = () => {
        resetEntry();
        currentFormMode = 'create';
        qualificationForm.action = qualificationForm.dataset.createUrl;
        basicTitle.textContent = 'Ingresar calificación';
        basicSubtitle.textContent = 'Completa los datos del instrumento y del evento.';
        basicDialog?.showModal();
    };

    const openEditOrCopyModal = async (mode) => {
        if (!selectedRow) return;
        resetEntry();
        currentFormMode = mode;
        try {
            const response = await window.fetchWithJWT(selectedRow.dataset.detailUrl);
            if (!response.ok) {
                alert('No se pudo obtener el detalle de la calificación.');
                return;
            }
            const data = await response.json();
            fillFormFromDetail(data, { isCopy: mode === 'copy' });

            if (mode === 'edit') {
                qualificationForm.action = selectedRow.dataset.editUrl;
                basicTitle.textContent = 'Modificar calificación';
                basicSubtitle.textContent =
                    selectedRow.dataset.isLocal === 'true'
                        ? 'Actualiza los datos del registro seleccionado.'
                        : 'Se creará una versión local del corredor sobre este registro de Bolsa.';
            } else {
                qualificationForm.action = qualificationForm.dataset.createUrl;
                basicTitle.textContent = 'Copiar calificación';
                basicSubtitle.textContent =
                    'Revisa la secuencia de evento sugerida y ajusta los datos para el nuevo registro.';
            }
            basicDialog?.showModal();
        } catch (error) {
            console.error('Error al cargar detalle:', error);
            alert('Error de red al cargar los datos del registro.');
        }
    };

    btnCreate?.addEventListener('click', openCreateModal);
    btnEdit?.addEventListener('click', () => openEditOrCopyModal('edit'));
    btnCopy?.addEventListener('click', () => openEditOrCopyModal('copy'));

    btnDelete?.addEventListener('click', () => {
        if (!selectedRow || selectedRow.dataset.isLocal !== 'true') return;
        deleteTargetLabel.textContent = selectedRow.dataset.label;
        deleteStatus.textContent = '';
        deleteDialog?.showModal();
    });

    document.querySelectorAll('[data-close-delete]').forEach((btn) => {
        btn.addEventListener('click', () => deleteDialog?.close());
    });

    deleteForm?.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (!selectedRow) return;
        const confirmBtn = document.getElementById('confirm-delete-btn');
        confirmBtn.disabled = true;
        deleteStatus.textContent = 'Eliminando registro…';
        try {
            const response = await window.fetchWithJWT(selectedRow.dataset.deleteUrl, {
                method: 'DELETE',
                headers: {
                    'X-CSRFToken': getCsrfToken(),
                },
            });
            const result = await response.json();
            if (!response.ok) {
                deleteStatus.textContent = (result.errors || ['Error al eliminar.']).join(' ');
                return;
            }
            window.location.reload();
        } catch (error) {
            deleteStatus.textContent = 'No se pudo eliminar. Revisa tu conexión.';
        } finally {
            confirmBtn.disabled = false;
        }
    });

    updateSaveButton();
    updateToolbarState();

    basicForm.addEventListener('submit', (event) => {
        event.preventDefault();
    });

    if (new URLSearchParams(window.location.search).get('nuevo') === '1') {
        openCreateModal();
    }

    document.querySelectorAll('[data-open-dialog]').forEach((button) => {
        button.addEventListener('click', () => {
            const targetDialog = document.getElementById(button.dataset.openDialog);
            button.closest('dialog')?.close();
            targetDialog?.showModal();
        });
    });

    document.querySelectorAll('[data-next-dialog]').forEach((button) => {
        button.addEventListener('click', () => {
            const currentDialog = button.closest('dialog');
            const nextDialog = document.getElementById(button.dataset.nextDialog);
            if (currentDialog?.id === 'basic-dialog') {
                if (!basicForm.reportValidity()) {
                    return;
                }
                const values = new FormData(basicForm);
                for (const [name, value] of values.entries()) {
                    const target = document.getElementById(`entry-${name}`);
                    if (target && name !== 'isfut_isift') {
                        target.value = value;
                    }
                }
                document.getElementById('entry-isfut_isift').value =
                    basicForm.querySelector('[name="isfut_isift"]').checked
                        ? 'on'
                        : '';

                if (loadedDetail && loadedDetail.entry_mode === 'factors') {
                    invalidateCalculation({ clearFactors: false });
                    qualificationForm.querySelector('[data-tab="factors"]').click();
                } else if (loadedDetail && loadedDetail.entry_mode === 'amounts') {
                    invalidateCalculation({ clearFactors: false });
                    qualificationForm.querySelector('[data-tab="amounts"]').click();
                    entryStatus.textContent =
                        'Presiona "Calcular factores" para recalcular antes de guardar.';
                } else {
                    invalidateCalculation({ clearFactors: true });
                    qualificationForm.querySelector('[data-tab="amounts"]').click();
                }
            }
            currentDialog?.close();
            nextDialog?.showModal();
        });
    });

    document.querySelectorAll('[data-close-dialog]').forEach((button) => {
        button.addEventListener('click', () => {
            resetEntry();
            button.closest('dialog')?.close();
        });
    });

    document.querySelectorAll('[data-tab]').forEach((tab) => {
        tab.addEventListener('click', () => {
            const dialog = tab.closest('dialog');
            const selectedPanel = tab.dataset.tab;

            dialog.querySelectorAll('[data-tab]').forEach((item) => {
                const isSelected = item === tab;
                item.classList.toggle('active', isSelected);
                item.setAttribute('aria-selected', String(isSelected));
            });

            dialog.querySelectorAll('[data-panel]').forEach((panel) => {
                panel.hidden = panel.dataset.panel !== selectedPanel;
            });
            entryModeInput.value = selectedPanel;
            updateSaveButton();
            entryStatus.textContent =
                selectedPanel === 'amounts' && !calculationIsCurrent
                    ? 'Completa todos los montos 8–33 y calcula los factores.'
                    : '';
        });
    });

    amountInputs.forEach((input) => {
        input.addEventListener('input', () => {
            input.removeAttribute('aria-invalid');
            invalidateCalculation({ clearFactors: true });
            if (entryModeInput.value === 'amounts') {
                entryStatus.textContent =
                    'Los montos cambiaron. Vuelve a calcular antes de grabar.';
            }
        });
    });

    qualificationForm
        .querySelectorAll('[name^="factor_"]')
        .forEach((input) => {
            input.addEventListener('input', () => {
                invalidateCalculation();
            });
        });

    document.querySelectorAll('[data-calculate-factors]').forEach((button) => {
        button.addEventListener('click', async () => {
            const missingAmounts = amountInputs.filter(
                (input) => input.value.trim() === '',
            );
            amountInputs.forEach((input) => {
                input.setAttribute(
                    'aria-invalid',
                    String(missingAmounts.includes(input)),
                );
            });
            if (missingAmounts.length) {
                invalidateCalculation();
                entryStatus.textContent =
                    'Completa todos los montos 8–33; escribe 0 si alguno no aplica.';
                missingAmounts[0].focus();
                return;
            }

            invalidateCalculation();
            entryStatus.textContent = 'Calculando factores…';
            button.disabled = true;
            try {
                const response = await window.fetchWithJWT(qualificationForm.dataset.calculateUrl, {
                    method: 'POST',
                    body: new FormData(qualificationForm),
                    headers: {
                        'X-CSRFToken': getCsrfToken(),
                    },
                });
                const result = await response.json();
                if (!response.ok) {
                    entryStatus.textContent = result.errors.join(' ');
                    return;
                }
                for (const [number, value] of Object.entries(result.factors)) {
                    qualificationForm.querySelector(
                        `[name="factor_${number}"]`,
                    ).value = value;
                }
                factorResults.forEach((resultField) => {
                    resultField.textContent =
                        result.factors[resultField.dataset.factorResult];
                });
                denominatorResult.textContent = result.denominator;
                calculatedPreview.hidden = false;
                calculatedPreview.open = true;
                calculationIsCurrent = true;
                calculationConfirmedInput.value = 'true';
                updateSaveButton();
                entryStatus.textContent =
                    'Factores calculados. Revisa el resultado y graba cuando esté listo.';
            } catch (error) {
                entryStatus.textContent =
                    'No se pudo calcular. Revisa tu conexión e inténtalo nuevamente.';
                console.error('Error al calcular factores:', error);
            } finally {
                button.disabled = false;
            }
        });
    });

    qualificationForm?.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (
            entryModeInput.value === 'amounts' &&
            !calculationIsCurrent
        ) {
            entryStatus.textContent =
                'Completa todos los montos 8–33 y calcula los factores antes de grabar.';
            return;
        }
        entryStatus.textContent = 'Guardando calificación…';
        saveButton.disabled = true;

        const isEdit = currentFormMode === 'edit';
        const formData = new FormData(qualificationForm);

        try {
            const response = await window.fetchWithJWT(qualificationForm.action, {
                method: isEdit ? 'PUT' : 'POST',
                body: isEdit ? new URLSearchParams(formData) : formData,
                headers: {
                    'X-CSRFToken': getCsrfToken(),
                },
            });
            const result = await response.json();
            if (!response.ok) {
                entryStatus.textContent = result.errors.join(' ');
                return;
            }
            const pageUrl = new URL(window.location.href);
            pageUrl.searchParams.delete('nuevo');
            window.location.assign(pageUrl);
        } catch (error) {
            entryStatus.textContent =
                'No se pudo guardar. Revisa tu conexión e inténtalo nuevamente.';
            console.error('Error al guardar la calificación:', error);
        } finally {
            updateSaveButton();
        }
    });

    document.getElementById('search-form')?.addEventListener('reset', () => {
        window.setTimeout(() => {
            window.location.href = window.location.pathname;
        }, 0);
    });

    [basicDialog, factorDialog].forEach((dialog) => {
        if (!dialog) return;
        dialog.addEventListener('cancel', () => {
            resetEntry();
        });
        dialog.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                event.preventDefault();
                resetEntry();
                dialog.close();
            }
        });
        dialog.addEventListener('click', (event) => {
            if (event.target === dialog) {
                resetEntry();
                dialog.close();
            }
        });
    });
});