# tools/mapping

Nástroje na mapovanie interiéru telefónom, s ktorým sa potom určuje poloha z obrazu namiesto
zarovnania zo značiek. Prečo a ako, je v
[návrhu lokalizácie bez značiek](../../docs/2026-10-02-navrh-lokalizacie-bez-znaciek.md).

Zatiaľ je tu len príprava notebooku. Monitor, spracovanie mapy a mapovací režim v appke
pribudnú postupne.

## Príprava notebooku

```powershell
powershell -ExecutionPolicy Bypass -File tools\mapping\setup.ps1
```

Skript nainštaluje, čo chýba, a čo už je, preskočí. Dá sa preto spúšťať opakovane, napríklad
keď niečo zlyhá na sieti. Na konci vypíše kontrolu; každý riadok `CHÝBA` má pri sebe radu.

| čo | kam | načo |
|---|---|---|
| Python 3.12, Git, ffmpeg, scrcpy | cez `winget` | základ; scrcpy zrkadlí obrazovku telefónu |
| prostredie Pythonu | `%USERPROFILE%\frilens-venv` | všetky balíky nižšie, oddelené od zvyšku systému |
| Rerun, numpy, OpenCV | do prostredia, podľa `requirements.txt` | živý monitor |
| PyTorch s CUDA | do prostredia, z download.pytorch.org | výpočet mapy na grafickej karte |
| hloc, pycolmap, LightGlue | `%USERPROFILE%\hloc`, do prostredia | výpočet mapy a určenie polohy záberu |

Prostredie aj hloc sú mimo repa, lebo majú spolu okolo 6 GB.

Len monitor, bez výpočtu mapy (rýchle, stačí na prehrávanie logov):

```powershell
powershell -ExecutionPolicy Bypass -File tools\mapping\setup.ps1 -MonitorOnly
```

### Keď niečo nesedí

| hlásenie | príčina |
|---|---|
| `PyTorch vidí grafickú kartu` chýba | starý ovládač NVIDIA. Aktualizovať a skript spustiť znova; PyTorch bez CUDA sám preinštaluje |
| PyTorch sa nenainštaloval ani z jedného variantu | skúsiť konkrétny: `-Cuda cu128`; zoznam variantov je na pytorch.org v časti Get Started |
| `ffmpeg` alebo `scrcpy` chýba hneď po inštalácii | PATH sa zmenil v registri; stačí nový PowerShell |
| `Chýba winget` | Microsoft Store, aplikácia App Installer |
| `adb` chýba | Unity Hub, modul Android Build Support k verzii Unity projektu |

## Spojenie s telefónom

Káblom, cez `adb`. Monitor si pri štarte bude sám nastavovať presmerovanie, takže sa appka
pripojí na notebook bez Wi-Fi a telefón sa popri tom nabíja. Kábel musí prenášať dáta, nie len nabíjať.
