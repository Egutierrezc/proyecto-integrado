(() => {
    const nativeFetch = window.fetch.bind(window);
    let refreshPromise = null;

    const csrfToken = () =>
        document.querySelector('[name="csrfmiddlewaretoken"]')?.value || '';

    window.fetchWithJWT = async (input, init) => {
        const response = await nativeFetch(input, init);
        const requestUrl = new URL(
            typeof input === 'string' ? input : input.url,
            window.location.href,
        );
        if (
            response.status !== 401 ||
            requestUrl.pathname.startsWith('/api/jwt/')
        ) {
            return response;
        }

        if (!refreshPromise) {
            refreshPromise = nativeFetch('/api/jwt/refresh/', {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'X-CSRFToken': csrfToken(),
                },
            }).finally(() => {
                refreshPromise = null;
            });
        }
        const refreshed = await refreshPromise;
        if (!refreshed.ok) {
            return response;
        }
        return nativeFetch(input, init);
    };
})();
