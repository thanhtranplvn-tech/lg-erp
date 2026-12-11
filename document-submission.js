for (const form of document.querySelectorAll('[data-document-form]')) {
    const kind = form.elements.namedItem('kind');
    const reviewer = form.elements.namedItem('reviewer');
    const signer = form.elements.namedItem('signer');
    const partner = form.elements.namedItem('partner');
    const description = form.elements.namedItem('description');
    const title = form.elements.namedItem('title');
    const draft = form.querySelector('button[value="save"]');
    const contractReviewers = reviewer.querySelectorAll('[data-contract-only]');

    function updateRequirements() {
        const isContract = kind.value === 'contract' || kind.value === 'appendix';
        partner.required = isContract;
        signer.required = isContract;
        if (isContract) partner.pattern = '.*\\S.*';
        else partner.removeAttribute('pattern');
        for (const option of contractReviewers) {
            if (!isContract && option.selected) reviewer.value = '';
            option.disabled = !isContract;
            option.hidden = !isContract;
        }
    }

    reviewer.required = true;
    description.required = true;
    draft?.addEventListener('click', event => {
        if (!title.reportValidity()) event.preventDefault();
    });
    kind.addEventListener('change', updateRequirements);
    updateRequirements();
}
