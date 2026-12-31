# Kreator maszyn wirtualnych VMware

Aplikacja webowa tworząca maszyny w istniejącym klastrze vSphere z obrazów ISO. Dla Ubuntu Server (24.04+) i
Debian netinst (12+) instaluje system, konfiguruje sieć i usługi, a potem potwierdza wynik z wnętrza gościa.

- Backend: Python, FastAPI, pyVmomi, REST vCenter, PostgreSQL; osobny proces `worker` z trwałą kolejką.
- Frontend: React + TypeScript, serwowany przez Caddy (HTTPS).

## 1. Wymagania

- Docker z Compose v2, ok. 2 GB RAM i miejsce na ISO (domyślnie limit 8 GiB na plik, 5 GiB rezerwy).
- vCenter 7.0 lub nowszy, konto z dostępem do API hasłem.
- Dla VM: dostęp do repozytorium pakietów (lub lokalnego mirrora / proxy) i DNS.

## 2. Uruchomienie

```powershell
powershell -ExecutionPolicy Bypass -File scripts/init.ps1
```

Na Linuksie: `sh scripts/init.sh`. Skrypt tworzy `secrets/db_password`, `secrets/app_key` i `.env`.
**Zrób kopię `secrets/app_key`** – bez niego nie da się odszyfrować hasła vCenter.

W `.env` ustaw `APP_HOSTNAME` (nazwa/IP w przeglądarce) i `BIND_ADDRESS` (`0.0.0.0`, aby wystawić w LAN).

```powershell
docker compose up -d --build
```

Pierwszy administrator (hasło min. 12 znaków, wpisywane interaktywnie):

```powershell
docker compose exec api python -m app.cli create-admin
```

Aplikacja: `https://localhost:8443`. Certyfikat wystawia lokalne CA Caddy – przeglądarka go nie zna.
Zaimportuj je jako zaufany urząd (lub podmień w `deploy/Caddyfile` na własny certyfikat: `tls /plik.crt /plik.key`):

```powershell
docker compose cp web:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
```

## 3. Połączenie z vCenter (bez wgrywania CA)

1. *Ustawienia → Połączenie z vCenter*: adres, login, hasło → **Zapisz** → **Testuj połączenie**.
2. Certyfikat zaufany w kontenerze i zgodny z adresem: nic więcej nie trzeba.
3. Nieznany wystawca (np. VMCA): aplikacja pobiera certyfikat **bez wysyłania danych logowania** i pokazuje
   adres, wystawcę, ważność i SHA-256.
4. **Sprawdź odcisk niezależnie**, np. po SSH na VCSA:
   ```sh
   /usr/lib/vmware-vmafd/bin/vecs-cli entry getcert --store MACHINE_SSL_CERT --alias __MACHINE_CERT \
     | openssl x509 -noout -fingerprint -sha256
   ```
   Alternatywa: odczyt certyfikatu przeglądarką z zaufanej stacji administracyjnej
   ([KB Broadcom 82548](https://knowledge.broadcom.com/external/article?legacyId=82548)).
5. Zgodny odcisk → **Zaufaj temu certyfikatowi**.

Odcisk jest przypisany do pary adres:port, sprawdzany przy każdym połączeniu TLS przed wysłaniem czegokolwiek
(SOAP, REST, transfer ISO, worker) i przetrwa restart kontenerów.

**Wymiana certyfikatu:** połączenia i zadania są przerywane. Kliknij **Sprawdź certyfikat**, zweryfikuj nowy
odcisk i zatwierdź go ponownie.

**Własne CA (opcjonalnie):** *Zaawansowane → Własne CA (PEM)*. Przy przypiętym odcisku decyduje odcisk –
usuń przypięcie, aby weryfikować łańcuch.

## 4. Minimalne uprawnienia konta vCenter

Utwórz rolę i przypisz ją z propagacją do używanego centrum danych (lub wybranych obiektów):

| Grupa | Uprawnienia |
|---|---|
| Datastore | AllocateSpace, Browse, FileManagement |
| Network | Assign |
| Resource | AssignVMToPool |
| VirtualMachine.Inventory | Create |
| VirtualMachine.Config | AddNewDisk, AddRemoveDevice, AdvancedConfig, Annotation, CPUCount, Memory, Settings |
| VirtualMachine.Interact | PowerOn, DeviceConnection, SetCDMedia |

`System.View` jest nadawane automatycznie. Test połączenia sprawdza uprawnienia **na poziomie centrum danych**,
więc przy rolach nadanych tylko na podfolderach może zgłosić braki na wyrost.

## 5. Potrzebne połączenia

| Skąd | Dokąd | Po co |
|---|---|---|
| przeglądarka | aplikacja :8443 | interfejs |
| api, worker | vCenter :443 | SOAP, REST, transfer ISO (`/folder`) |
| api, worker | releases.ubuntu.com, cdimage.ubuntu.com, changelogs.ubuntu.com, cdimage.debian.org :443 | obrazy |
| VM | repozytorium pakietów / proxy, DNS | instalacja |

VM **nie** łączy się z aplikacją. Wynik wraca przez VMware GuestInfo (`guestinfo.vmcreator.result`),
odczytywany z vCenter. SSH i zdalny PostgreSQL nie są potrzebne do weryfikacji. Upload ISO na datastore idzie
przez vCenter; aplikacja nie łączy się z ESXi.

## 6. Pierwsze wdrożenie

1. *Obrazy ISO* → **Pobierz najnowszy** (Ubuntu Server lub Debian netinst) albo prześlij własny plik.
   Własny plik wymaga **Zweryfikuj z manifestem** lub oznaczenia jako zaufany przez administratora.
2. *Profile* → np. „Serwer WWW” → **Użyj** → uzupełnij lokalizację, nazwę, sieć i konto.
3. Podsumowanie → **Sprawdź konfigurację** → **Utwórz i zainstaluj**. Przeglądarkę można zamknąć.
4. *Zadania* pokazują etapy. „Gotowa” oznacza potwierdzenie z zainstalowanego systemu.

## 7. Jak działa instalacja

Weryfikacja → VM (instanceUuid = identyfikator wdrożenia, rozruch: dysk, potem CD) → spersonalizowana kopia ISO
(xorriso) → transfer do `vmcreator-iso/<zadanie>/` → instalacja → wyłączenie → odłączenie i usunięcie nośnika →
dyski dodatkowe (puste) → start → weryfikacja.

- Ubuntu: `autoinstall.yaml` w katalogu głównym, argument `autoinstall`, wariant minimalny z
  `casper/install-sources.yaml`, sieć dopasowana po MAC.
- Debian: `preseed.cfg` dołączony do initrd, więc statyczny adres działa bez DHCP.
- Nośnik i kopia robocza zawierają skrót hasła (SHA-512 crypt). Są usuwane po użyciu; do tego czasu każdy, kto
  może czytać datastore, może go odczytać.

## 8. Rozwiązywanie problemów

| Objaw | Co sprawdzić |
|---|---|
| „Nie potwierdzono zakończenia instalacji” | konsola VM: brama, DNS, mirror; limit `INSTALL_TIMEOUT_MINUTES` |
| „system nie przesłał wyniku” | w gościu `systemctl status vmc-verify open-vm-tools` |
| „Nie wiadomo, czy…” po restarcie | sprawdź zadania i VM w vCenter, dopiero potem **Ponów etap** |
| błąd TLS / zmieniony certyfikat | rozdział 3 |
| nazwa lub IP zajęte po nieudanym wdrożeniu | usuń VM w vCenter, potem **Zwolnij nazwę i IP** |
| inne | `docker compose logs api worker` |

Aplikacja nigdy nie usuwa maszyn ani dysków.

## 9. Tryb symulacji i testy

`APP_MODE=simulation` w `.env` uruchamia fikcyjny klaster (żółty pasek w interfejsie). Nie włącza się sam po
błędzie połączenia.

```powershell
docker compose -f compose.test.yaml run --rm --build tests
```

```powershell
docker compose -f compose.test.yaml down -v
```

### Instalacja Debiana w QEMU (bez vCenter)

Pobiera aktualny netinst (z weryfikacją podpisu, ok. 800 MB), buduje nośnik kodem aplikacji, instaluje
bezobsługowo i sprawdza system przez SSH. Bez KVM instalacja trwa ok. 16 minut. Najpierw
`docker compose build api`, potem kolejno:

```powershell
docker build -t vmcreator-e2e e2e
```

```powershell
docker run --rm -v vmc-e2e:/work vmcreator-e2e download
```

```powershell
docker run --rm -v vmc-e2e:/work vmcreator-e2e build efi
```

```powershell
docker run --rm -v vmc-e2e:/work vmcreator-e2e install
```

```powershell
docker run --rm -v vmc-e2e:/work vmcreator-e2e check
```

Zamiast `efi` można podać `bios`. Usunięcie pobranego ISO i danych testu: `docker volume rm vmc-e2e`.

Praca nad interfejsem: `npm --prefix frontend ci`, `npm --prefix frontend run dev` (API na :8000 lub `API_URL`).

### Test integracyjny w odizolowanym vSphere

Użyj osobnego folderu, puli, datastore i sieci testowej. Nie wykonuj na produkcji.

| ID | Kroki | Oczekiwane |
|---|---|---|
| A | Ubuntu Server, DHCP, SSH + Nginx; potem restart VM | adres z DHCP, HTTP potwierdzone |
| B | Debian netinst, VLAN bez DHCP: db-01, 192.168.10.30/255.255.255.0, brama .1, DNS .2, PostgreSQL | po restarcie `ip route`, DNS, SSH, `pg_isready` |
| C | Ubuntu statycznie i Debian z DHCP; wariant bez SSH i z Apache | jak wyżej |
| D | obcy ISO, Ubuntu Mini ręcznie, zły podpis, brak miejsca, zła grupa portów, powtórzony IP, konto bez uprawnień | czytelne błędy, brak zmian |
| E | 2 VM z profilu, `docker compose restart worker` po utworzeniu pierwszej, podwójne kliknięcie | brak duplikatów i reinstalacji |
| F | brak CA: zaufany certyfikat i przypięcie; restart; podmiana certyfikatu; własne CA; złe hasło | jak w rozdziale 3 |

## 10. Stan weryfikacji

**Sprawdzone automatycznie (49 testów w kontenerach, PostgreSQL):**
- walidacja sieci, preseed, autoinstall, GRUB, sumy; budowa nośnika prawdziwym xorriso na **syntetycznym** ISO;
- TLS: przypięcie, podmiana certyfikatu (serwer nie otrzymuje ani bajtu), własne CA, odnowienie sesji REST;
- prawdziwy adapter pyVmomi/REST na symulatorze **vcsim**: inwentarz, tworzenie VM, rozruch, upload, CD,
  dyski, zasilanie, sprzątanie, zatwierdzanie odcisku przez API;
- podpis manifestu (klucz testowy), przekierowania tylko do oficjalnych hostów.

**Sprawdzone ręcznie:** podpisy i wykrywanie wydań na prawdziwych serwerach dystrybucji (Debian 13.8.0,
Ubuntu 26.04.1 i 26.10, bez pobierania ISO); start `docker compose` i wdrożenie przez HTTPS z restartem workera.

**Debian 13.8.0 netinst w QEMU** (scenariusz B: db-01, 192.168.10.30/24, brama .1, DNS .2, SSH + PostgreSQL):
bezobsługowa instalacja i wyłączenie w BIOS i UEFI; po starcie z dysku zgodne hostname, adres, trasa i DNS,
PostgreSQL gotowy, root i hasła w SSH wyłączone, brak skrótu hasła w logach, a skrypt weryfikujący daje raport
oceniony przez aplikację jako „Gotowa”. Różnice wobec vSphere: emulowany sprzęt, raport przechwycony zamiast
wysłania przez GuestInfo, a `open-vm-tools` nie działa poza VMware. OVMF z Debiana nie widzi dysku PVSCSI, więc
start zainstalowanego systemu w UEFI sprawdzono na virtio-scsi (PVSCSI – w BIOS). Pełną instalację UEFI
wykonano przed dodaniem pakietów `dbus`/`libpam-systemd`, BIOS – po.

**Tylko w symulacji:** przebieg instalacji, raport z gościa, kreator i profile w interfejsie.

**Do potwierdzenia na rzeczywistym klastrze i prawdziwych ISO (nie testowane):**
- pełna instalacja Ubuntu Server ze spersonalizowanego ISO (nietestowana) i Debiana na wirtualnym sprzęcie VMware,
  w tym start UEFI z dysku PVSCSI;
- odczyt GuestInfo ustawionego przez `vmware-rpctool` z `config.extraConfig`;
- transfer przez `/folder` i minimalny zestaw uprawnień na prawdziwym vCenter;
- rozproszone i opaque (NSX) grupy portów, klastry bez DRS, NFS/vSAN, VMCA.

**Ograniczenia:** jedna karta sieciowa, tylko IPv4 i amd64, jedno vCenter. Na NFS i vSAN oferowany jest tylko
Thin. Konflikty IP wykrywane są wyłącznie między wdrożeniami aplikacji. Testy A–F z tabeli nie zostały wykonane
na vSphere.
