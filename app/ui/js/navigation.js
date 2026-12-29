
function saveScrollPosition() {
    sessionStorage.setItem("krediEkstreScrollPosition", window.scrollY);
}
const APP_FLASH_STORAGE_KEY = "krediEkstreFlashMessage";
function redirectWithFlash(url, message, type = "success", preserveScroll = true) {
    sessionStorage.setItem(APP_FLASH_STORAGE_KEY, JSON.stringify({ message, type }));
    if (preserveScroll) saveScrollPosition();
    window.location.assign(url);
}

export { APP_FLASH_STORAGE_KEY, redirectWithFlash, saveScrollPosition };
