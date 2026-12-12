# tools/mapping

Nástroje na mapovanie interiéru telefónom, s ktorým sa potom určuje poloha z obrazu namiesto
zarovnania zo značiek. Prečo a ako, je v
[návrhu lokalizácie bez značiek](../../docs/2026-10-02-navrh-lokalizacie-bez-znaciek.md).

Zatiaľ je tu príprava notebooku a monitor. Mapovací režim v appke a výpočet mapy pribudnú
([návrh domáceho testu](../../docs/2026-12-12-navrh-domaceho-testu-mapovania.md)).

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

## Monitor

Kreslí mapovací prechod v Rerune: trasu, body ARCore, pokrytie podľa toho, z koľkých smerov
bolo miesto vidieť, náhľad kamery a varovania. Čo presne a prečo, je v
[návrhu domáceho testu](../../docs/2026-12-12-navrh-domaceho-testu-mapovania.md#monitor).

```powershell
$py = "$env:USERPROFILE\frilens-venv\Scripts\python.exe"
& $py tools\mapping\frilens_monitor.py --selftest         # logika bez telefónu a bez okna
& $py tools\mapping\frilens_monitor.py replay <log.csv>   # starý log FriLens
& $py tools\mapping\frilens_monitor.py live               # telefón na kábli
& $py tools\mapping\frilens_monitor.py demo               # v druhom okne: falošný telefón pre live
```

`live` počúva na `127.0.0.1:47800` a každé 3 s obnovuje `adb reverse`, takže kábel sa dá
vytiahnuť a zapojiť znova. Záznam ide do `Documents\Robin\unity\frilens\logs\monitor-….rrd`,
pri `replay` vedľa logu. Formát správ z telefónu je opísaný v [`protocol.py`](protocol.py).

| varovanie | kedy |
|---|---|
| strata sledovania | ARCore nehlási `Tracking` |
| skok | póza sa medzi dvoma správami (≤ 0,25 s) posunie o viac než 0,3 m |
| rýchle otáčanie | nad 60°/s dlhšie než 1 s |
| rozmazané | ostrosť náhľadu pod `--blur` (predvolene 50, nastaviť podľa prvého behu) |
| kábel | 2 s bez dát |

**Viewer beží na porte 9877**, nie na predvolenom 9876 Rerunu. Port 9876 má na `127.0.0.1`
obsadený MCP doplnok Blendera, a kým je Blender otvorený, klient by sa rozprával s ním
(`h2 protocol error`). Viewer sa spúšťa sám a ostáva otvorený aj po skončení monitora; ďalšie
spustenie ho použije znova.

## Spojenie s telefónom

Káblom, cez `adb`. Monitor si pri štarte sám nastavuje presmerovanie, takže sa appka
pripojí na notebook bez Wi-Fi a telefón sa popri tom nabíja. Kábel musí prenášať dáta, nie len nabíjať.
