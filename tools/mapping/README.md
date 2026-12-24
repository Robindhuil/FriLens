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
& $py tools\mapping\frilens_map.py build <logs>\frilens-A-map1 <logs>\frilens-B-map1   # spojená mapa
& $py tools\mapping\frilens_map.py localize <logs>\frilens-…-map1-hloc <logs>\frilens-…-map2
& $py tools\mapping\frilens_map.py place <logs>\frilens-…-map1-hloc   # hotovú mapu nasadí znova, sekundy
```

**Čo mapa berie z ARCore.** Dvojice snímok jednej relácie vzdialené viac než 3 m sa nepárujú
a polohy prvého prechodu idú do COLMAPu ako priors, inak sa mapa na rovnakých dverách zloží na
seba ([break room](../../docs/findings/2026-12-22-break-room-zamena-dveri-a-priory.md)). Kde
ARCore skočil, prechod sa delí a priors, mierka aj odchýlka sú z najdlhšieho úseku. Náklon mapy
sa berie z natočení kamery, z polôh len kurz, posun a mierka: v rovnej chodbe polohy náklon
neurčia ([chodby](../../docs/findings/2026-12-24-chodby-naklon-mapy-a-dva-smery.md)).

**Mapa z viacerých kusov.** Keď COLMAP cestu tam a späť nespojí, kusy s aspoň 10 snímkami sa
nasadia na ARCore každý zvlášť (`pieces` v `alignment.json`) a `localize` hľadá vo všetkých.
Správa vtedy v riadku „kusov mapy“ hlási nesplnenú hranicu, aj keď sa mapa dá použiť: kusy voči
sebe drží len ARCore, nie obraz.

Mapa z verzie pred 24. 12. 2026 potrebuje raz `place` a potom znova `localize`. Ten použije
uložené príznaky a páry, takže trvá asi minútu a pol namiesto štvrťhodiny.

**Spojená mapa** vznikne z viacerých prechodov naraz, aj z rôznych relácií. Snímky všetkých
idú do jednej rekonštrukcie a spoja sa podľa obrazu: dvojice cez prechody nájde NetVLAD, pózy
ARCore vyberajú dvojice len vnútri svojho prechodu, lebo iná relácia má iný počiatok a kurz.
Metre a osi berie mapa z prvého prechodu, takže ten má byť ten najlepší. Výstup je
`<prvý>+<čas-mapN ďalších>-hloc`. Správa pri každom ďalšom prechode uvádza, koľko jeho snímok
sa do mapy dostalo a pri koľkých z nich jeho vlastný ARCore po fite kurzu sedí s mapou do
25 cm (nízke číslo: skoky ARCore alebo zlé spojenie). Telefón a GoPro sa nemiešajú.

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

## Živá poloha

Telefón pošle snímku, notebook ju nájde v mape a vráti, kde v súradniciach ARCore mapa leží
([návrh](../../docs/2026-12-24-navrh-ziveho-testu.md)). Počíta to
[`frilens_live.py`](frilens_live.py), spúšťa sa cez monitor:

```powershell
& $py tools\mapping\frilens_monitor.py live --locate <…-hloc>          # monitor aj odpovedá na snímky
& $py tools\mapping\frilens_live.py --selftest                         # logika bez hloc a bez telefónu
& $py tools\mapping\frilens_live.py check <…-hloc> <prechod>           # nahraný prechod proti localize
& $py tools\mapping\frilens_live.py check <…-hloc> <prechod> --port --seconds 60   # to isté cez bežiaci monitor
```

Nahratie sietí a mapy trvá asi 15 s, až potom sa monitor začne pripájať. V Rerune sa po prvej
nájdenej snímke ukážu body mapy (oranžové), v stave pribudne riadok *poloha* a vedľa logov sa píše
`<log>-map<n>-live.csv`: čo telefón dostal a kde v mape kamera bola. Appka sa pýta od verzie
0.5.0-alpha, a len pri zapnutom `map`.

`check` potrebuje hotový `localize` toho istého prechodu v tej istej mape a s ním sa porovná. Bez
`--port` počíta každú snímku, asi 1 s na jednu. S `--port` sa tvári ako telefón v reálnom čase, takže
sa na snímky, ktoré pribudnú počas čakania na odpoveď, nepýta. Návratový kód 2 znamená, že niektorá
hranica neprešla. V dlhej chodbe nemusí prejsť prekryv: porovnáva sa s ARCore cez celý prechod a ten
tam driftuje o desiatky centimetrov.

Otočenie obrazu voči kamere sa berie z najlepšej mapy toho telefónu, ako v `localize`. Bez mapy
z neho monitor na snímky neodpovie polohou a dôvod napíše do varovaní.

## GoPro ako druhá kamera

GoPro HERO13 na jednom držiaku s telefónom: telefón robí ARCore a monitor ako doteraz, GoPro
natáča video. Z neho sa po prechode vyberú snímky s pózami z ARCore a postaví sa z nich mapa
tými istými nástrojmi. Prečo a ako, je v [návrhu](../../docs/2026-12-13-navrh-gopro.md).
Treba FriLens 0.4.2 alebo novší, ktorý píše `poses.csv`.

```powershell
$py = "$env:USERPROFILE\frilens-venv\Scripts\python.exe"
& $py tools\mapping\frilens_monitor.py live --gopro             # GoPro na USB nájde sama
& $py tools\mapping\frilens_gopro.py --selftest                 # GPMF, zhoda času, výber
& $py tools\mapping\frilens_gopro.py <logs>\frilens-…-map1      # vyrobí <logs>\frilens-…-map1-gopro
& $py tools\mapping\frilens_map.py build <logs>\frilens-…-map1-gopro
```

**Postup prechodu:**

1. GoPro: v nastaveniach USB zvoliť režim GoPro Connect (nie MTP), kábel do notebooku, na karte
   voľné miesto (asi 13,5 GB na 30 minút).
2. Spustiť monitor s `--gopro`. V stave musí byť „GoPro: pripravená“ a vo varovaniach žiadne
   „nemá správne nastavenie“. Monitor kameru sám prepne na Pro, PAL, 2,7K 4:3, 100 fps, Linear
   a HyperSmooth Off.
3. Na telefóne zapnúť `map` a počkať na „GoPro nahráva, kývni“.
4. Kývnutie: postáť na mieste a 3 až 5 s otáčať držiakom tam a späť okolo všetkých osí, od
   pomalého po rýchle, asi do 90 °/s. Varovanie rýchleho otáčania je vtedy očakávané. Nesmie byť
   také prudké, aby ARCore stratil sledovanie. Potom skenovať ako doteraz.
5. Na konci znova kývnutie a vypnúť `map`. Monitor zastaví nahrávanie a video stiahne na
   pozadí do `<logs>\frilens-…-mapN\gopro\` spolu s `gopro.json` (asi 6 minút na 13 GB).
6. Počkať na „GoPro: prechod N stiahnutý“ a potom `tools\pull-logs.ps1`.

Keď sťahovanie zlyhá, súbory ostanú na karte a ich mená sú v `gopro.json`. Dajú sa skopírovať
do `gopro\` ručne. Pri ukončení monitora (Ctrl+C) sa bežiace nahrávanie zastaví a čaká sa na
stiahnutie. GoPro sa bez keep-alive od monitora po chvíli vypne a jej USB sieť zmizne. Monitor
ju potom nenájde, takže ju treba zapnúť pred jeho štartom.

**`frilens_gopro.py`** prečíta gyroskop z videa (GPMF cez ffmpeg) a porovná ho s otáčaním
telefónu z `poses.csv`. Tak nájde posun a rozchod hodín. Potom vyberie snímky rovnako ako
appka, po 30 cm alebo 10°, a z najbližších 0,3 s vždy ten, pri ktorom sa GoPro najmenej
otáčala. Vybrané snímky vytiahne ffmpeg na grafickej karte (NVDEC), 30 minút videa trvá okolo
20 minút. Bez karty NVIDIA treba v `extract` vynechať `-hwaccel` a `hwdownload`. ffmpeg je
z winget (`winget install Gyan.FFmpeg`).

Snímky sa ukladajú otočené o 90° proti smeru hodín, teda tak, ako ukladá snímky telefón na
výšku. SuperPoint ani LightGlue nie sú voči otočeniu odolné a bez toho sa telefón v mape
z GoPro našiel len v 10 % snímok. Otočenie predpokladá GoPro na ležato a telefón na výšku.

Výstup `frilens-…-mapN-gopro\` má tvar prechodu z telefónu: snímky, `frames.csv` s nulovými
`fx…cy` (COLMAP si parametre objektívu dopočíta) a `capture.json`. Pribudnú `sync.json`
a `sync.png`, kde sú obe krivky otáčania po zarovnaní na kontrolu okom. Keď korelácia vyjde
pod 0,8, skript skončí chybou a zapíše len tieto dva súbory.

## Spojenie s telefónom

Káblom, cez `adb`. Monitor si pri štarte sám nastavuje presmerovanie, takže sa appka
pripojí na notebook bez Wi-Fi a telefón sa popri tom nabíja. Kábel musí prenášať dáta, nie len nabíjať.
