for (const form of document.querySelectorAll('[data-document-form]')) {
    const kind = form.elements.namedItem('kind');
    const reviewer = form.elements.namedItem('reviewer');
    const contractFields = form.querySelector('[data-document-contract]');
    const contractReviewers = reviewer.querySelectorAll('[data-contract-only]');

    function updateReviewers() {
        const isContract = kind.value === 'contract' || kind.value === 'appendix';
        if (isContract) contractFields.open = true;
        for (const option of contractReviewers) {
            if (!isContract && option.selected) reviewer.value = '';
            option.disabled = !isContract;
            option.hidden = !isContract;
        }
    }

    kind.addEventListener('change', updateReviewers);
    updateReviewers();
}
