    const $ = id => document.getElementById(id);
    const flashStorageKey = 'krediEkstreFlashMessage';

    function showLoginToast(message, type = 'success') {
        const container = $('loginToastContainer');
        if (!container) return;
        while (container.children.length >= 3) container.firstElementChild?.remove();
        const toast = document.createElement('div');
        toast.className = `toast show login-toast ${type === 'success' ? 'is-success' : 'is-danger'}`;
        toast.setAttribute('role', 'status');
        const icon = document.createElement('i');
        icon.className = `bi ${type === 'success' ? 'bi-check-circle-fill' : 'bi-exclamation-circle-fill'}`;
        const content = document.createElement('div');
        const title = document.createElement('strong');
        title.textContent = type === 'success' ? 'İşlem tamamlandı' : 'İşlem tamamlanamadı';
        const body = document.createElement('span');
        body.textContent = message;
        content.append(title, body);
        const copy = document.createElement('button');
        copy.type = 'button'; copy.className = 'login-toast-copy'; copy.setAttribute('aria-label', 'Bildirimi kopyala'); copy.title = 'Kopyala'; copy.innerHTML = '<i class="bi bi-copy"></i>';
        copy.addEventListener('click', async () => { try { await navigator.clipboard.writeText(message); copy.innerHTML = '<i class="bi bi-check2"></i>'; } catch { copy.hidden = true; } });
        const close = document.createElement('button');
        close.type = 'button'; close.className = 'login-toast-close'; close.setAttribute('aria-label', 'Kapat'); close.innerHTML = '<i class="bi bi-x-lg"></i>';
        const progress = document.createElement('span'); progress.className = 'login-toast-progress'; progress.setAttribute('aria-hidden', 'true');
        const instance = bootstrap.Toast.getOrCreateInstance(toast, { autohide: false });
        const remove = () => instance.hide();
        close.setAttribute('data-bs-dismiss', 'toast');
        toast.addEventListener('hidden.bs.toast', () => { instance.dispose(); toast.remove(); }, { once: true });
        close.addEventListener('click', remove);
        toast.append(icon, content, copy, close, progress); container.appendChild(toast);
        instance.show();
        window.setTimeout(remove, 3000);
    }

    try {
        const flash = JSON.parse(sessionStorage.getItem(flashStorageKey) || 'null');
        sessionStorage.removeItem(flashStorageKey);
        if (flash?.message) showLoginToast(flash.message, flash.type || 'success');
    } catch {
        sessionStorage.removeItem(flashStorageKey);
    }

    $('togglePasswordBtn').addEventListener('click', () => {
        const passwordInput = $('password');
        const toggleIcon = $('toggleIcon');
        const isPassword = passwordInput.type === 'password';
        passwordInput.type = isPassword ? 'text' : 'password';
        toggleIcon.className = `bi bi-eye${isPassword ? '' : '-slash'}`;
        const label = isPassword ? 'Şifreyi gizle' : 'Şifreyi göster';
        $('togglePasswordBtn').setAttribute('aria-label', label);
        $('togglePasswordBtn').title = label;
    });

    $('loginForm').addEventListener('submit', function() {
        const submitBtn = $('submitBtn');
        const icon = submitBtn.querySelector('.btn-icon');
        const text = submitBtn.querySelector('.btn-text');

        submitBtn.disabled = true;
        submitBtn.setAttribute('aria-busy', 'true');
        icon.className = 'spinner-border spinner-border-sm btn-icon';
        text.textContent = 'Giriş yapılıyor…';
    });

    window.addEventListener('pageshow', (e) => {
        if (e.persisted || performance.getEntriesByType("navigation")[0]?.type === "back_forward") {
            window.location.reload();
        }
    });
