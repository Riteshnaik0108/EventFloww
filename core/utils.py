from django.utils.http import url_has_allowed_host_and_scheme


def safe_next(request, default):
    """Redirect target from ?next= / hidden 'next' field, but only if it stays on this site."""
    target = request.POST.get('next') or request.GET.get('next') or ''
    ok = url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return target if ok and target else default
