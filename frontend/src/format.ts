export const bytes = (value: number) => {
  if (value >= 1024 ** 4) return `${(value / 1024 ** 4).toFixed(2)} TiB`;
  if (value >= 1024 ** 3) return `${(value / 1024 ** 3).toFixed(1)} GiB`;
  return `${(value / 1024 ** 2).toFixed(0)} MiB`;
};
export const date = (value?: string | null) => (value ? new Date(value).toLocaleString("pl-PL") : "—");

export const STATUS: Record<string, string> = {
  queued: "W kolejce", running: "W toku", ready: "Gotowa", failed: "Błąd", completed: "Zakończone",
  needs_attention: "Nie potwierdzono – wymaga weryfikacji", cancelled: "Anulowane",
  waiting_console: "Instalator uruchomiony — wymagana obsługa w konsoli",
};
export const STAGES: Record<string, string> = {
  validate: "Weryfikacja konfiguracji", create_vm: "Utworzenie maszyny", prepare_media: "Przygotowanie nośnika",
  upload_media: "Transfer ISO na datastore", attach_media: "Podłączenie nośnika",
  power_on_installer: "Uruchomienie instalatora", wait_install: "Instalacja systemu",
  detach_media: "Odłączenie nośnika i sprzątanie", add_disks: "Dyski dodatkowe",
  boot_system: "Start systemu z dysku", verify: "Weryfikacja w systemie gościa", download: "Pobieranie i weryfikacja",
};
