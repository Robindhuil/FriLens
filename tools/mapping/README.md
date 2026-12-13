# tools/mapping

Nástroje na mapovanie interiéru telefónom, s ktorým sa potom určuje poloha z obrazu namiesto
zarovnania zo značiek. Prečo a ako, je v
[návrhu lokalizácie bez značiek](../../docs/2026-10-02-navrh-lokalizacie-bez-znaciek.md).

Je tu príprava notebooku, monitor a výpočet mapy; mapovací režim je vo FriLens od 0.4.0-alpha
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

Kreslí mapovací prechod v Rerune a po každom prechode zapíše jeho súhrn. Čo presne a prečo, je
v [návrhu vývojárskeho GUI](../../docs/2026-12-13-navrh-vyvojarskeho-gui.md) a v
[návrhu domáceho testu](../../docs/2026-12-12-navrh-domaceho-testu-mapovania.md#monitor).

- **Karta Skenovanie:** 3D (trasa, body ARCore, telefón), **pôdorys** zhora (pokrytie po bunkách
  0,5 m: červená 1 smer, žltá 2, zelená 3 a viac; trasa, snímky, telefón s kužeľom pohľadu,
  mriežka 1 m), **stav** (mapuje/nemapuje, snímky, pokrytie v %, dráha, sledovanie, kábel,
  batéria, teplota, miesto, fps, otáčanie, ostrosť), kamera a varovania.
- **Karta Telefón:** grafy batérie, teploty, voľného miesta, fps, otáčania (s hranicou 30 °/s)
  a ostrosti.

```powershell
$py = "$env:USERPROFILE\frilens-venv\Scripts\python.exe"
& $py tools\mapping\frilens_monitor.py --selftest         # logika bez telefónu a bez okna
& $py tools\mapping\frilens_monitor.py replay <log.csv>   # starý log FriLens
& $py tools\mapping\frilens_monitor.py live               # telefón na kábli
& $py tools\mapping\frilens_monitor.py demo               # v druhom okne: falošný telefón pre live
```

`live` počúva na `127.0.0.1:47800` a každé 3 s obnovuje `adb reverse`, takže kábel sa dá
vytiahnuť a zapojiť znova. Každá relácia appky (log z telefónu) má vlastnú nahrávku
`Documents\Robin\unity\frilens\logs\monitor-<log>.rrd`; pri `replay` ide záznam vedľa logu.
Formát správ z telefónu je opísaný v [`protocol.py`](protocol.py), stav telefónu prichádza ako
`stat` raz za sekundu (od FriLens 0.4.1).

**Súhrn prechodu:** keď sa vo FriLens vypne `map` (alebo sa ukončí monitor), vznikne
`<log>-map<N>-monitor.md` a `.json` a pribudne riadok do `logs\prechody.csv`, spoločnej tabuľky
všetkých prechodov (trvanie, snímky, dráha, pokrytie v %, straty, skoky, varovania, výpadky
kábla, batéria, teplota, miesto, fps). Výpočet je v [`monitor_passes.py`](monitor_passes.py).

| varovanie | kedy |
|---|---|
| strata sledovania | ARCore nehlási `Tracking` |
| skok | póza sa medzi dvoma správami (≤ 0,25 s) posunie o viac než 0,3 m |
| rýchle otáčanie | nad 30 °/s dlhšie než 1 s; FriLens vtedy nesníma (hranica `MappingCapture`) |
| rozmazané | ostrosť náhľadu pod `--blur` (predvolene 10, náhľad má 480 px) |
| kábel | 2 s bez dát |
| batéria | pod 15 % a nenabíja sa |
| prehrievanie | tepelný stav Androidu 4 a viac alebo batéria nad 42 °C (stav 3 hlási MIUI už pri nabíjaní) |
| miesto | na telefóne pod 1 GB |
| zápis nestíha | vo fronte viac než 10 snímok |
| zlyhané snímky | pribudli zlyhané snímky |

**Viewer beží na porte 9877**, nie na predvolenom 9876 Rerunu. Port 9876 má na `127.0.0.1`
obsadený MCP doplnok Blendera, a kým je Blender otvorený, klient by sa rozprával s ním
(`h2 protocol error`). Viewer sa spúšťa sám a ostáva otvorený aj po skončení monitora; ďalšie
spustenie ho použije znova.

**Rozloženie posiela monitor pri každom štarte ako aktívne.** Rerun si pamätá posledné
rozloženie každej aplikácie (`%APPDATA%\rerun\data\blueprints\apps\frilens_monitor`) a predvolené
inak ignoruje; tak sa 13. 12. stalo, že nový pôdorys nebolo vidno. Úpravy rozloženia vo vieweri
preto ďalší štart monitora prepíše.

## Mapa a lokalizácia

```powershell
$py = "$env:USERPROFILE\frilens-venv\Scripts\python.exe"
& $py tools\mapping\frilens_map.py --selftest      # matematika bez hloc
& $py tools\mapping\frilens_map.py --smoke         # hloc na vzorke sacre_coeur (prvýkrát sťahuje váhy)
& $py tools\mapping\frilens_map.py build <logs>\frilens-…-map1
& $py tools\mapping\frilens_map.py localize <logs>\frilens-…-map1-hloc <logs>\frilens-…-map2
```

`build` píše vedľa prechodu priečinok `…-hloc` s mapou (`sfm/`), nasadením na ARCore
(`alignment.json`), správou (`report.md`), pôdorysom (`plan.png`: zelené snímky sú v mape,
červené nie) a mračnom bodov pre Rerun (`map.rrd`). `localize` píše do `…-hloc\localize-…`
správu a `results.csv` po snímkach. Prechod z tej istej relácie (rovnaký log) sa porovnáva
s pózou ARCore priamo, prechod z iného dňa po fite kurzu a posunu. Hranice áno/nie sú zo
[specu](../../docs/2026-12-12-navrh-domaceho-testu-mapovania.md#kritériá); návratový kód 2
znamená, že niektorá neprešla.

`camera_roll_deg` v správe je otočenie obrazu voči kamere Unity. Má byť násobok 90°; inak
snímky a pózy nesedia (zlá `m_Transformation` vo FriLens alebo oneskorená póza).

To otočenie patrí telefónu, nie mape. `localize` ho preto neberie z mapy, v ktorej hľadá, ale
zo všetkých máp v priečinku logov, ktoré nasnímal ten istý telefón v tej istej orientácii
(`capture.json`), vyberie tú s najmenšou odchýlkou mimo osi (`camera_tilt_deg`). Správa
uvádza, odkiaľ je. `--offset-from <…-hloc>` vynúti konkrétnu mapu.

Prvé spustenie stiahne váhy NetVLAD (529 MB) a LightGlue (45 MB) do
`%USERPROFILE%\.cache\torch\hub`. Vzorka `sacre_coeur` (10 fotiek) trvá s nimi asi minútu.

Párovanie beží bez procesov `DataLoader`: na Windows si každý nahrá celý PyTorch s CUDA a vedľa
otvoreného Unity to vyčerpalo stránkovací súbor (`WinError 1455`). Ak sa hlásenie vráti pri
veľkej mape, treba zavrieť Unity alebo zväčšiť stránkovací súbor.

## Spojenie s telefónom

Káblom, cez `adb`. Monitor si pri štarte sám nastavuje presmerovanie, takže sa appka
pripojí na notebook bez Wi-Fi a telefón sa popri tom nabíja. Kábel musí prenášať dáta, nie len nabíjať.
