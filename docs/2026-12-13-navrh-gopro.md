# Návrh: GoPro HERO13 ako druhá kamera pri mapovaní

**Verzia:** 0.4.2-alpha · **Dátum:** 2026-12-13 · **Stav:** návrh schválený, implementácia
nezačatá

Mapu dnes stavia [`frilens_map.py`](../tools/mapping/frilens_map.py) zo snímok telefónu
([ADR 012](decisions/012-poloha-z-obrazu-namiesto-znaciek.md)). Snímky sú tým horšie, čím
rýchlejšie sa telefón otáča: ostrosť doma klesla zo 179 pri pomalom otáčaní na 109 pri
otáčaní nad 30 °/s. GoPro HERO13 má širší záber a pri 100 fps kratšiu expozíciu (1/100 s). Z videa sa
navyše dá vybrať najostrejší snímok z okolia, nie len ten, ktorý padol na spúšť.

Telefón a GoPro budú na jednom držiaku a oba na kábli v notebooku. Telefón robí to isté
čo doteraz: ARCore, snímky a správy pre monitor. GoPro natáča video. Po prechode sa
z videa vyberú snímky, každý dostane pózu z ARCore z toho istého okamihu a mapa sa z nich
postaví tými istými nástrojmi. **Cieľ:** jeden dlhý prechod bytom dá mapu z telefónu aj mapu
z GoPro a tie sa dajú porovnať. Na boarde to je karta *Spike: GoPro 13 ako kamera pre mapu,
telefón pre ARCore*.

## Rozhodnutia

| otázka | rozhodnutie |
|---|---|
| upevnenie | jeden držiak, oba objektívy čo najbližšie pri sebe a otočené rovnakým smerom |
| pripojenie | telefón aj GoPro na kábli v notebooku |
| ovládanie GoPro | monitor cez Open GoPro po USB (HTTP), nie ručne |
| zhoda času | gyroskop GoPro proti otáčaniu telefónu z ARCore, kývnutie na začiatku a na konci |
| póza snímky z GoPro | póza telefónu z ARCore v čase snímky; vzdialenosť objektívov (pár cm) sa zanedbáva |
| parametre objektívu GoPro | dopočíta COLMAP, žiadna kalibrácia vopred |
| čo musí byť hotové pred dlhým prechodom | appka 0.4.2 a monitor; prevod videa stačí po ňom, ale overí sa na minútovom teste |

## Overené na kamere (2026-12-13)

GoPro v režime USB *GoPro Connect* sa vo Windows ukáže ako sieťový adaptér `UsbNcm Host
Device`. Notebook dostal adresu `172.27.116.53` a kamera počúva na `172.27.116.51:8080`.
Adresa má tvar `172.2X.1YZ.51`, kde XYZ sú posledné tri číslice sériového čísla (…716).
Kamera hlási verziu Open GoPro 2.0 a firmvér H24.01.02.02.00.

Pôvodne bola kamera v jednoduchom ovládaní (Easy), NTSC, 4K 16:9 pri 60 fps, objektív
Linear, HyperSmooth Low. Batéria mala 69 % a na karte bolo voľných 24,8 GB.

**Ovládanie cez kábel funguje** (skúšobné skripty, dva krátke klipy):

| čo | výsledok |
|---|---|
| `wired_usb`, `keep_alive` | 200, do 0,2 s |
| `shutter/start` | odpoveď po 0,64 s, status 10 = 1 po 0,70 s |
| `shutter/stop` | status 10 aj 8 na 0 po 1,9 s |
| `media/list` | nový súbor sa objaví hneď po zastavení (`GX010264.MP4`, `GX010265.MP4`) |
| sťahovanie `/videos/DCIM/…` | 37,5 MB/s, takže 13 GB za asi 6 minút |
| status 70, 54, 6 | batéria 69 → 66 %, voľné miesto v KB, prehriatie 0 |

**Nastavenia.** V režime Easy kamera odmietne každé nastavenie obrazu (403 s prázdnym
`available_options`). Po prepnutí na Pro (`175 = 1`) to platí takto:

- HERO13 má snímky za sekundu v nastavení **234**, nie v 3, a pomer strán zapisuje aj do
  `193` (Framing).
- Pri 4:3 kamera ponúka len 2,7K (`2 = 111`, 2704 × 2028), a to len pri jednej frekvencii:
  120 fps pri NTSC alebo 100 fps pri PAL. Pri 16:9 ponúka 5.3K až 1080, pri 8:7 5.3K a 4K,
  ale pri 8:7 len objektív Wide.
- Linear spolu so 4:3 a vypnutým HyperSmooth kamera prijme.
- Nové hodnoty sa v `/gopro/camera/state` objavia až po 0,5 až 1 s.
- Odmietnutie s neplatnou hodnotou vráti `supported_options` (všetko, čo kamera pozná).
  S platnou, ale práve nedostupnou hodnotou vráti `available_options` (čo sa dá teraz).

**GPMF v klipe** (prúd 3, `gpmd`; ffmpeg `-map 0:3 -c copy -f data`): `GYRO` pri 200 Hz
(`SCAL` 939, rad/s, poradie osí `ORIN` ZXY), `ACCL` pri 200 Hz a `CORI` (orientácia
kamery) pri frekvencii videa. Ďalej je tam `SHUT` (expozícia) a `ISOE`. Typy GPMF sa
musia preložiť na `struct`: `s` → `h`, `S` → `H`, `l` → `i`, `L` → `I`.

**Obraz.** 2,7K 4:3 pri 120 fps: H.265, 60 Mb/s, čiže asi 13,5 GB za 30 minút. Expozícia
v obývačke cez deň bola 1/121 s pri ISO 1587.

**Kamera ostala nastavená** na Pro, PAL, 4:3, 2,7K, 100 fps, Linear a HyperSmooth Off.
Ovládanie cez kábel je vrátené (`wired_usb?p=0`). PAL je zvolený preto, že sieť je
50 Hz: pri 100 fps a expozícii 1/100 s LED svetlá neblikajú a nerobia pruhy. Oba skúšobné
klipy ostali na karte.

**Trieda `GoPro` z monitora so skutočnou kamerou** (po implementácii, 2026-12-13):

- `find_camera` našla `172.27.116.51` a pripojenie s nastavením trvalo 1,1 s. Kontrola po
  1 s nenašla odchýlku a stav ukázal „pripravená · batéria 98 % · 25.8 GB voľných“.
- Kamera začala nahrávať 0,8 s po zapnutí `map` (`recording_seen` 0,63 s po žiadosti).
- Zastavenie a nový zoznam médií trvali 1,0 s, stiahnutie 4,96 s klipu 0,3 s.
- `gopro.json` mal všetky časy, nastavenia aj súbor.
- Klip mal 2704 × 2028 pri 100,00 fps, gyroskop 202 Hz a expozíciu 1/101 s pri ISO 1587.
  Dátový tok bol 25 Mb/s pri statickej scéne; pri pohybe bude vyšší.

GoPro sa bez keep-alive po chvíli vypne a jej USB sieť zmizne. Treba ju preto zapnúť pred
štartom monitora. Tretí skúšobný klip (`GX010266.MP4`) ostal na karte.

## 1. Appka 0.4.2

### Pózy každého snímku: `poses.csv`

`MappingCapture` počas prechodu zapisuje do priečinka prechodu ďalší súbor, jeden riadok
za každý snímok Unity:

```
time_s,tracking,px,py,pz,qx,qy,qz,qw
```

- `time_s` je na tých istých hodinách ako `frames.csv` (`Time.time`). Transform kamery
  prečítaný v `LateUpdate` v snímke k patrí k obrazu ARCore zo snímky k−1; ten istý posun
  rieši odložená póza v `frames.csv`. Riadok preto dostane čas predchádzajúceho snímku a časy
  v oboch súboroch sa zhodujú.
- `tracking` je 1 alebo 0, s tou istou podmienkou, akou sa rozhoduje o snímkach
  (`SessionTracking` a žiadny dôvod straty sledovania).
- Píše hlavné vlákno cez `StreamWriter` s vyrovnávacou pamäťou a `Flush` raz za sekundu.
  Pri 25 až 30 fps a 30 minútach to je asi 50 000 riadkov, zhruba 3 MB.
- `End()` súbor zavrie hneď.

Pózy každého snímku slúžia na zhodu času (otáčanie telefónu) aj na pózy snímok z GoPro
(interpolácia). Riedke pózy v `frames.csv` na to nestačia.

### Kontrola miesta pri `map-start`

`Begin()` prečíta `PhoneStatus.Read().FreeBytes`. Pod 1 GB prechod nezačne. Do logu ide
udalosť `map-unavailable; free 0.8 GB` a HUD ostane na „map“. 1 GB stačí na asi 3 400 snímok
(0,29 MB na snímku), čiže na vyše pol hodiny. Hranica je rovnaká ako varovanie monitora. Keď
sa miesto zistiť nedá (editor), kontrola sa preskočí. Čistenie stiahnutých prechodov
z telefónu, ktoré je na tej istej karte, ostáva na neskôr.

### Ukončenie mapovania bez blokovania

Dnes `End()` na hlavnom vlákne čaká až 5 s na zapisovacie vlákno (`m_Worker.Join(5000)`),
takže AR dovtedy stojí. Po zmene:

- `End()` uzavrie frontu a `poses.csv` a hneď sa vráti. `stat` hneď hlási `on: false`
  a `queue` postupne klesá.
- Zapisovacie vlákno po poslednej snímke samo zavrie `frames.csv`.
- `LateUpdate` zistí, že vlákno skončilo, a až potom zapíše `map-stop … saved … failed …`.
- Kým vlákno ešte píše, `map-start` sa odmietne udalosťou `map-busy`, aby nový prechod
  nezačal počas zápisu predošlého.
- `OnDisable` (vypínanie appky) čaká ďalej až 5 s. Appka vtedy končí a nemá čo blokovať,
  a vlákno na pozadí by inak zahodilo snímky z fronty.

Verzia v `AndroidBuilder.cs` stúpne na 0.4.2.

## 2. Monitor: ovládanie GoPro

Nový modul `tools/mapping/gopro.py` používa len štandardnú
knižnicu (`urllib`, `threading`). Monitor ho zapne voľbou `frilens_monitor.py live --gopro
[IP]`. Bez `--gopro` sa monitor správa ako doteraz.

**Hľadanie kamery.** Bez IP monitor prejde adresy notebooku, nájde tú v tvare
`172.2X.1YZ.N` a skúsi `172.2X.1YZ.51`.

**Pri pripojení** (aj po každom znovupripojení):

1. `GET /gopro/camera/control/wired_usb?p=1`.
2. Nastavenia v tomto poradí cez `GET /gopro/camera/setting?setting=…&option=…`:

   | nastavenie | ID | hodnota |
   |---|---|---|
   | ovládanie | 175 | 1 (Pro); v Easy kamera odmietne všetko ostatné |
   | proti blikaniu | 134 | 1 (PAL, sieť 50 Hz) |
   | pomer strán | 108 | 0 (4:3); rozlíšenie sa samo zmení na 2,7K (`2 = 111`) |
   | snímky za sekundu | 234 | 2 (100) |
   | objektív | 121 | 4 (Linear) |
   | HyperSmooth | 135 | 0 (Off) |

   Odmietnutie (403) vráti `available_options` a monitor ich vypíše. Po 1 s monitor prečíta
   `/gopro/camera/state` (nové hodnoty sa tam objavia s oneskorením). Ak sa niektoré
   nastavenie nezhoduje, varuje so skutočnou hodnotou a s `2` (rozlíšenie).
3. `GET /gopro/camera/keep_alive` každé 3 s, ako odporúča Open GoPro.
4. Stav `/gopro/camera/state` každé 2 s: status 10 (nahráva), 70 (batéria v %),
   54 (voľné miesto v KB) a 6 (prehrieva sa).

**Zapnutie `map`** (`map.on` v `stat` prejde z false na true):

- Monitor si zapamätá zoznam médií (`/gopro/media/list`) a pošle `shutter/start`.
- Do `gopro.json` zapíše čas telefónu v okamihu žiadosti a v okamihu, keď status 10 prvý raz
  ukáže nahrávanie.
- Potom ohlási INFO „GoPro nahráva, kývni“.

Čas telefónu pozná monitor tak, že si pri každej správe z telefónu pamätá rozdiel medzi
časom telefónu a vlastnými hodinami. Kábel pridá milisekundy a hrubý odhad potrebuje presnosť
na sekundu.

**Vypnutie `map`** (`map.on` prejde z true na false):

1. Monitor pošle `shutter/stop` a počká, kým status 10 klesne na 0.
2. Rozdiel nového a zapamätaného zoznamu médií sú súbory tohto prechodu: všetky kapitoly
   `.MP4`, bez `.LRV` a `.THM`. Dlhé video GoPro delí na kapitoly po približne 4 GB.
3. Súbory sa sťahujú na pozadí cez `/videos/DCIM/{priečinok}/{súbor}` do
   `LOGS\<log>-map<n>\gopro\`, najprv ako `.part` a po dokončení sa premenujú. Ich zoznam
   ide do `gopro.json`.

`pull-logs.ps1` neskôr stiahne prechod z telefónu do toho istého priečinka. `adb pull` obsah
zlúči a priečinok `gopro\` nechá tak.

```json
{"camera": "HERO13 Black", "serial": "C3531325298716", "firmware": "H24.01.02.02.00",
 "settings": {"108": 0, "2": 4, "3": 5, "121": 4, "135": 0},
 "start_request_phone_s": 812.43, "recording_seen_phone_s": 813.40,
 "stop_request_phone_s": 2601.10,
 "files": [{"dir": "100GOPRO", "name": "GX010123.MP4", "size": 4012345678, "downloaded": true}]}
```

**Vlákno.** Všetky žiadosti na GoPro idú cez jedno vlákno s frontou príkazov a časovým
limitom 3 s (sťahovanie má vlastný). Príjem z telefónu sa tak nezasekne ani pri odpojenej
kamere.

**Stav v Rerune.** Do textu stavu pribudne riadok GoPro, napríklad
`GoPro: nahráva 04:12 · batéria 69 % · 24,8 GB`, `GoPro: sťahuje prechod 2, 3,1 z 14,8 GB`
alebo `GoPro: nedostupná`.

**Varovania.** Používajú rovnaký mechanizmus ako varovania telefónu: každé sa ohlási raz pri
prekročení hranice.

| varovanie | kedy |
|---|---|
| ERROR „GoPro nenahráva“ | `map` beží a status 10 je 0 dlhšie ako 5 s |
| ERROR „GoPro nedostupná“ | tri neúspešné žiadosti za sebou |
| ERROR „sťahovanie z GoPro zlyhalo: …“ | súbory ostali na karte, ich mená sú v `gopro.json` |
| WARN „GoPro sa prehrieva“ | status 6 |
| WARN „na GoPro ostáva X GB“ | pod 3 GB |
| WARN „GoPro batéria X %“ | pod 20 %; USB nabíja, ale slabý port nemusí stačiť |

Keď sťahovanie zlyhá, súbory sa dajú skopírovať z karty ručne do `gopro\` a prevod ich
nájde podľa mien v `gopro.json`.

**Pri ukončení** monitor najprv zastaví nahrávanie, ak ešte beží, a počká na stiahnutie
(Ctrl+C ho preruší a súbory ostanú na karte). Potom pošle `wired_usb?p=0`, aby sa GoPro dala
znova ovládať rukou.

**Samotest** pustí falošnú GoPro (`http.server` na 127.0.0.1) a overí tri veci:

- poradie žiadostí pri zapnutí a vypnutí `map`,
- výber nových súborov z rozdielu zoznamov,
- varovanie „GoPro nenahráva“.

## 3. Postup prechodu

1. **GoPro:** v nastaveniach USB zvoliť režim GoPro Connect (nie MTP), kábel do notebooku,
   karta s voľným miestom.
2. **Monitor:** spustiť `frilens_monitor.py live --gopro`. V stave musí byť „GoPro:
   pripravená“ a nesmie svietiť varovanie nastavení.
3. **Štart:** na telefóne zapnúť `map` a počkať na „GoPro nahráva“ vo varovaniach.
4. **Kývnutie:** postáť na mieste a 3 až 5 s otáčať držiakom tam a späť okolo všetkých osí,
   od pomalého po rýchle, približne do 90 °/s. Potom skenovať ako doteraz. Varovanie
   rýchleho otáčania sa počas kývnutia objaví a je očakávané. Kývnutie nesmie byť také
   prudké, aby ARCore stratil sledovanie.
5. **Koniec:** znova kývnutie a potom vypnúť `map`.
6. **Stiahnutie:** počkať na „GoPro: stiahnuté“ a potom spustiť `pull-logs.ps1`.

## 4. Prevod videa: `frilens_gopro.py`

```
py tools\mapping\frilens_gopro.py <LOGS\frilens-…-mapN>
```

Výsledok je nový priečinok `frilens-…-mapN-gopro\` vedľa prechodu.

### 4.1 Gyroskop z videa

ffprobe nájde v každej kapitole dátový prúd `gpmd` a dá časy jeho paketov. ffmpeg ho vytiahne
(`-map 0:<n> -c copy -f data`). Vlastný parser formátu GPMF (KLV) vyberie `GYRO`
a vydelí ho hodnotou `SCAL`. Typy GPMF sa prekladajú na `struct` (viď vyššie). Vzorky
paketu sa rozložia rovnomerne na jeho trvanie. Kapitoly idú za sebou, takže čas kapitoly k
začína súčtom dĺžok predošlých.

Výsledkom je čas videa a veľkosť uhlovej rýchlosti v rad/s. Používa sa len veľkosť, takže
nezáleží na poradí osí GoPro ani na tom, ako je na držiaku natočená. ffmpeg 9.1 je na
notebooku nainštalovaný cez winget a OpenCV je vo venv. Nič nové sa neinštaluje.

### 4.2 Otáčanie telefónu

Z riadkov `poses.csv` so sledovaním 1 sa spočíta uhlová rýchlosť medzi susednými pózami:
`2·acos(|q₁·q₂|) / dt`. Medzery dlhšie ako 0,2 s sa nepočítajú.

### 4.3 Zhoda času

Model je `t_telefón = a + b · t_video`. Obe krivky sa prevzorkujú na 100 Hz a vyhladia oknom
0,2 s. Hrubý odhad `a₀` je `recording_seen_phone_s` z `gopro.json`.

Z otáčania telefónu sa vyradia skoky nad 10 rad/s. Ruka sa tak rýchlo neotáča; sú to skoky
ARCore pri obnovení sledovania. Prvý prechod ich mal 74 a 20 rad/s a korelácia s nimi vyšla
0,47, bez nich 0,92.

1. `a` sa hľadá v rozsahu ±5 s okolo `a₀` normalizovanou krížovou koreláciou cez celý
   prechod, s `b = 1`.
2. Rozchod hodín `b` sa určí z okien po 30 s s krokom 15 s po celom prechode. Každé okno dá
   vlastný posun a počítajú sa len okná so zhodou aspoň 0,85. Cez ich posuny sa preloží
   priamka. Pri menej než troch oknách alebo kratšom rozsahu ako 60 s ostane `b = 1`.
   Pôvodne mali `b` určiť len okraje s kývnutiami. Na prvom prechode to dalo podľa
   vyhladenia čokoľvek od −26 do −97 ppm, lebo koncové okno padlo do úseku, kde sa appka
   zasekávala.
3. Snímky sa vyberajú len z úseku videa, ktorý dobré okná pokrývajú. Hodiny telefónu
   (`Time.time` v Unity) totiž pri zaseknutí dlhšom ako 1/3 s zastanú (Maximum Allowed
   Timestep) a posun potom skočí. Na prvom prechode bolo 22 medzier presne 333,3 ms a okná
   po nich ukázali posun o 100 až 190 ms. Oprava patrí do appky.

Výsledok sa prijme, keď je korelácia celého prechodu aspoň 0,8 a `b` sa od 1 líši najviac
o 200 ppm. Inak skript skončí chybou a zapíše len `sync.json` a `sync.png`, aby bolo vidno
prečo. `sync.json` obsahuje a, b, koreláciu a všetky použité okná. V `sync.png` sú obe
krivky po zarovnaní na kontrolu okom.

### 4.4 Výber snímok

Každý snímok videa dostane čas telefónu (z čísla snímku a fps kapitoly) a pózu interpoláciou
z `poses.csv`: polohu lineárne, rotáciu cez slerp. Snímky mimo sledovania alebo v medzere sa
preskočia. Na výber sa video **nedekóduje**.

Spúšťač je ten istý ako v appke: posun o 30 cm alebo otočenie o 10° od poslednej vybranej
snímky. Keď je spúšťač splnený, zo snímok nasledujúcich 0,3 s sa vyberie ten, pri ktorom sa
GoPro podľa gyroskopu otáčala najmenej. Pri expozícii 1/100 s robí rozmazanie hlavne
otáčanie: chôdza 0,5 m/s posunie obraz za ten čas o 5 mm. Vybraný snímok je odvtedy
referencia pre spúšťač.

Pôvodne sa mal vyberať najostrejší snímok podľa rozptylu Laplaciánu. To by však znamenalo
dekódovať každý snímok a OpenCV dekóduje 2,7K HEVC len 20 snímok za sekundu, takže 30 minút
videa pri 100 fps by trvalo vyše dvoch hodín. Merané 2026-12-13 na skúšobnom klipe.

Vybrané snímky sa z každej kapitoly vytiahnu jedným behom ffmpeg na grafickej karte (NVDEC,
`-hwaccel cuda`) s filtrom `select` a cez rúru idú do Pythonu v plnom rozlíšení:

- Filter sa číta zo súboru (`-/vf`), lebo tisíce snímok sa nezmestia do príkazového riadku
  Windows.
- Výraz musí byť vyvážený strom súčtov `eq(n,…)`. Plochý súčet ffmpeg odmietne nad
  100 členov; strom s 2 035 členmi prešiel.
- Na skúšobnom klipe to šlo rýchlosťou asi 140 snímok videa za sekundu, takže 30-minútový
  prechod potrvá okolo 20 minút. Bez karty NVIDIA treba vynechať `-hwaccel` a `hwdownload`
  (procesor, asi 100 snímok za sekundu).

### 4.5 Výstup

Priečinok má ten istý tvar ako prechod z telefónu:

- `NNNNN.jpg` v plnom rozlíšení, JPEG s kvalitou 95, **otočené o 90° proti smeru hodín**.
  Telefón na výšku ukladá snímky otočené o 90° (`camera_roll` ≈ 90°) a SuperPoint ani
  LightGlue nie sú voči otočeniu odolné. Na prvom prechode mala snímka telefónu so snímkou
  GoPro z toho istého okamihu medián 21 zhôd, s otočenou 591. Telefón sa v mape z neotočených
  snímok našiel v 10 % snímok, v mape z otočených v 83 %. Otočenie platí pre držiak s GoPro
  na ležato a telefónom na výšku. hloc obrázky pri extrakcii zmenšuje na
  1024 px (`superpoint_aachen`), takže rozlíšenie 2,7K stačí.
- `frames.csv` s rovnakou hlavičkou. `time_s` je čas telefónu, póza z interpolácie,
  `fx, fy, cx, cy` sú 0 a `ang_speed_dps` je rýchlosť otáčania GoPro podľa gyroskopu
  v čase snímky.
- `capture.json` s `device` „GoPro HERO13 Black“, `camera_configuration` napríklad
  „2704x2028 100 fps Linear“, `transformation` „None“ a menom zdrojového prechodu.
- `sync.json` a `sync.png`.

`build` a `localize` ostávajú bez zmeny:

- Nulové `fx` znamená, že `run_sfm` nedá COLMAP-u parametre objektívu. COLMAP si potom pre
  jednu kameru dopočíta model SIMPLE_RADIAL.
- Otočenie obrazu GoPro voči kamere Unity zistí `build` rovnako ako pri telefóne
  (`camera_offset`). GoPro je na držiaku na šírku a telefón na výšku.
- Mapa z GoPro má v `camera_key` iné zariadenie, takže `localize` jej otočenie nikdy
  nepoužije pre telefón.

**Samotest:**

- Zo syntetickej trajektórie sa vyrobí gyroskop s posunom 1,234 s a rozchodom hodín
  30 ppm. Skript musí nájsť oboje s toleranciou 5 ms a 5 ppm.
- Skok ARCore nad 10 rad/s sa z otáčania telefónu vyradí.
- Parser GPMF dostane ručne zložený blok KLV.
- Výber snímok sa overí na umelej trase a výraz pre ffmpeg na troch snímkach.

## 5. Vyhodnotenie

1. **Ten istý prechod, dve mapy:** `build <mapN>` a `build <mapN-gopro>`. Porovná sa podiel
   zaradených snímok, počet kúskov mapy, počet bodov, chyba zarovnania voči ARCore (poloha
   aj uhol) a čas výpočtu.
2. **Druhý prechod telefónom** s presahom, teda väčšinou cez tie isté miestnosti, sa
   lokalizuje v oboch mapách. Porovná sa podiel nájdených snímok a medián chyby polohy
   a uhla. To je rozhodujúce číslo: na fakulte bude polohu v mape hľadať telefón a mapa
   z GoPro je z inej kamery.
3. Výsledky idú do `docs/` ako doteraz a ku karte spiku.

GoPro sa oplatí, ak jej mapa zaradí aspoň toľko snímok ako mapa z telefónu a telefón sa
v nej nájde aspoň tak často a tak presne. Inak mapu bude naďalej robiť telefón.

## 6. Minútový test v obývačke

Pred dlhým prechodom sa overí:

- monitor GoPro nájde a nastavenia sedia, alebo je jasné, čo kamera odmietla;
- `map` zapnutím spustí nahrávanie, vypnutím ho zastaví a video sa stiahne do `gopro\`;
- `poses.csv` má 25 až 30 riadkov za sekundu a časy nadväzujú na `frames.csv`;
- `frilens_gopro.py` nájde posun s koreláciou aspoň 0,8 a `sync.png` sedí na oko;
- `build` postaví mapu z `mapN-gopro`;
- zmeria sa rýchlosť sťahovania z GoPro, aby bolo jasné, ako dlho sa bude čakať po dlhom
  prechode.

## Riziká

| riziko | čo s ním |
|---|---|
| vysoké ISO pri 1/100 s (doma cez deň 1587) | šum je pre črty menší problém ako rozmazanie; overí minútový test, na fakulte je svetla viac |
| gyroskop a obraz videa majú voči sebe malý posun | prejaví sa ako chyba zarovnania mapy z GoPro; `localize` už odhaduje oneskorenie, takže sa dá zmerať |
| ARCore pri kývnutí stratí sledovanie | medzery sa preskočia; kývnutie má byť mierne |
| rolling shutter bez HyperSmooth | pri 100 fps je krátky; výber najostrejšieho snímku ho pri otáčaní zmierni |
| GoPro sa na držiaku počas 30 minút prehreje | monitor sleduje status 6 |
| veľké video | 60 Mb/s, čiže asi 13,5 GB za 30 minút; na karte je 25,8 GB, sťahovanie asi 6 minút |

## Mimo rozsahu

- kalibrácia objektívu GoPro šachovnicou, keďže parametre dopočíta COLMAP;
- vzdialenosť medzi objektívmi na držiaku;
- spojenie mapy z telefónu a z GoPro do jednej mapy (karta *frilens_map.py build
  z viacerých prechodov*);
- ovládanie GoPro cez Wi-Fi alebo Bluetooth.

## Dotknuté súbory

| súbor | zmena |
|---|---|
| `Assets/_Game/Scripts/Runtime/MappingCapture.cs` | `poses.csv`, kontrola miesta, ukončenie bez blokovania |
| `Assets/_Game/Editor/AndroidBuilder.cs` | verzia 0.4.2 |
| `tools/mapping/gopro.py` | nový: klient Open GoPro a vlákno |
| `tools/mapping/frilens_monitor.py` | `--gopro`, riadok stavu, varovania, `gopro.json` |
| `tools/mapping/frilens_gopro.py` | nový: gyroskop, zhoda času, výber snímok, výstup |
| `tools/mapping/README.md`, `CHANGELOG.md` | postup prechodu s GoPro, záznam zmien |
