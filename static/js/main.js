document.addEventListener('DOMContentLoaded', function () {
    const repoInput = document.getElementById('repoUrlInput');
    const analyzeForm = document.getElementById('repoAnalyzeForm');
    const submitBtn = document.getElementById('analyzeSubmitBtn');
    const sampleButtons = document.querySelectorAll('[data-repo-url]');
    const loadingForms = document.querySelectorAll('[data-loading-form]');
    const deleteTriggers = document.querySelectorAll('.rs-delete-trigger');
    const deleteModalForm = document.getElementById('deleteConfirmForm');
    const deleteModalRepoName = document.getElementById('deleteRepoName');

    function setButtonLoading(button, isLoading) {
        if (!button) {
            return;
        }
        const label = button.querySelector('.rs-btn-label');
        const loading = button.querySelector('.rs-btn-loading');
        if (label && loading) {
            label.classList.toggle('d-none', isLoading);
            loading.classList.toggle('d-none', !isLoading);
        }
        button.disabled = isLoading;
    }

    function resetAllLoadingStates() {
        setButtonLoading(submitBtn, false);
        loadingForms.forEach(function (form) {
            const btn = form.querySelector('button[type="submit"]');
            setButtonLoading(btn, false);
        });
    }

    window.addEventListener('pageshow', resetAllLoadingStates);

    if (repoInput && sampleButtons.length > 0) {
        sampleButtons.forEach(function (button) {
            button.addEventListener('click', function () {
                const sampleUrl = button.getAttribute('data-repo-url');
                if (sampleUrl) {
                    repoInput.value = sampleUrl;
                    repoInput.focus();
                }
            });
        });
    }

    if (analyzeForm && submitBtn) {
        analyzeForm.addEventListener('submit', function () {
            if (repoInput && repoInput.value.trim() !== '') {
                setButtonLoading(submitBtn, true);
            }
        });
    }

    if (loadingForms.length > 0) {
        loadingForms.forEach(function (form) {
            form.addEventListener('submit', function () {
                const btn = form.querySelector('button[type="submit"]');
                setButtonLoading(btn, true);
            });
        });
    }

    if (deleteTriggers.length > 0 && deleteModalForm && deleteModalRepoName) {
        deleteTriggers.forEach(function (trigger) {
            trigger.addEventListener('click', function () {
                const deleteUrl = trigger.getAttribute('data-delete-url') || '';
                const repoName = trigger.getAttribute('data-repo-name') || 'this repository';
                deleteModalForm.setAttribute('action', deleteUrl);
                deleteModalRepoName.textContent = repoName;
            });
        });
    }
});
