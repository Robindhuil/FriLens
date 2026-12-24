# Changelog

Verzia projektu je konštanta `Version` v
[`Assets/_Game/Editor/AndroidBuilder.cs`](Assets/_Game/Editor/AndroidBuilder.cs). Odtiaľ sa
stampuje do `PlayerSettings.bundleVersion` aj do názvu priečinka s buildom. Je to jediné
miesto, kde sa mení.

Nový build: zdvihnúť `Version` aj `VersionCode`, dopísať riadok sem, spustiť
`FriLens > Build Android <verzia>`.

## [0.5.0-alpha] — nevydané

Živá poloha z obrazu, na test doma ([návrh](docs/2026-12-24-navrh-ziveho-testu.md)).

### Added

- **Appka sa pýta, kde je.** Keď monitor beží s `--locate <mapa>`, uložená snímka z režimu `map` ide
  aj do notebooku, najviac jedna naraz. Notebook vráti, kde v súradniciach ARCore mapa leží, a appka
  tam nakreslí jej body (`LiveMap`, oranžové) pod vlastnou kotvou. Odpoveď, počas ktorej ARCore skočil
  do iných súradníc, sa zahodí. Bez `--locate` sa appka správa ako doteraz.
- Riadok *Poloha* na mieste *Alignment*: `412 bodov · 1.1 s`, `nenájdená 3×` alebo `bez notebooku`. Prekryv budovy sa
  v živom teste sám skryje, tlačidlo ho vráti.
- V logu má každá odpoveď riadok `vps …` (inliery, oneskorenie, o koľko sa mapa pohla). `Mark` pridá
  riadok `mark-in-map N` s polohou a natočením telefónu v mape.
- `frilens_monitor.py live --locate <mapa>`: siete a mapa ostávajú v pamäti, odpoveď trvá asi 1 s
  a posiela sa medián posledných troch. `frilens_live.py check` to overí na nahranom prechode bez
  telefónu.
- `FriLens > Verify Live Map` v editore: správy z notebooku a poloha mapy.

## [0.4.3-alpha] — nevydané

Opravy po prvom prechode s GoPro
([výsledky](docs/2026-12-12-predbezne-vysledky-mapovania.md#gopro-ako-druhá-kamera-0-4-2-alpha-13-12-večer)).

### Fixed

- **Hodiny logov sa pri zaseknutí appky nezastavia.** `Time.time` v Unity rastie najviac
  o `Time.maximumDeltaTime` za snímku (predvolene 1/3 s), takže pri každom dlhšom zaseknutí
  zaostal za reálnym časom. Prvý prechod s GoPro mal 22 snímok presne 333,3 ms a hodiny
  telefónu sa voči kamere posunuli o 100–190 ms. `SessionLogger` pri štarte zdvihne limit na
  10 s. Týka sa to logu relácie, `frames.csv`, `poses.csv` aj správ pre monitor.
- **Strata sledovania uprostred behu už neprepne appku do náhľadu.** `SessionModeController`
  po 25 s v `SessionInitializing` vzdal AR natrvalo, aj keď telefón predtým sledoval. V holej
  chodbe by to ukončilo mapovací prechod a s opravou hodín vyššie by sa doňho započítalo celé
  zaseknutie, nie najviac 1/3 s. Limit teraz platí len do prvého sledovania.
- `frilens_gopro.py`: zhoda času vyradí skoky ARCore nad 10 rad/s (korelácia 0,47 → 0,92) a
  rozchod hodín počíta z 30-sekundových okien po celom prechode, nie len z okrajov. Snímky
  berie len z úseku, ktorý dobré okná pokrývajú.
- **Mapa sa v rovnej chodbe nenasadí naklonená.** Polohy kamery tam ležia na priamke a otočenie
  okolo nej neurčia, mapy z fakulty boli naklonené až o 44°. `frilens_map.py` berie náklon
  z natočení kamery (ARCore pozná zvislicu) a z polôh len kurz, posun a mierku
  ([zápis](docs/findings/2026-12-24-chodby-naklon-mapy-a-dva-smery.md)).
- **Kusy, ktoré COLMAP nespojí, sa nezahodia.** V chodbe sa cesta tam a späť niekedy nespojila
  a nástroj si nechal len väčšiu polovicu. Každý kus s aspoň 10 snímkami sa teraz nasadí na
  ARCore zvlášť a `localize` hľadá vo všetkých. Omrvinky pod 10 snímok sa už nerátajú ako kusy.
- **Rovnaké miesta ďaleko od seba mapu nezložia.** V break roome sa párovali dvojice rovnakých
  dverí 9 m od seba. Dvojice jednej relácie vzdialené podľa ARCore viac než 3 m sa vyradia
  a polohy ARCore prvého prechodu idú do COLMAPu ako priors
  ([zápis](docs/findings/2026-12-22-break-room-zamena-dveri-a-priory.md)).
- Skok ARCore (nad 1 m rýchlejšie než 2 m/s) rozdelí prechod pri stavbe mapy na úseky. Priors,
  mierka a odchýlka v správe sú z najdlhšieho.
- `frilens_gopro.py` ukladá snímky z GoPro otočené o 90° proti smeru hodín, ako telefón na
  výšku. SuperPoint ani LightGlue nie sú voči otočeniu odolné: telefón sa v mape
  z neotočených snímok našiel v 10 % snímok, z otočených v 83 %.

### Changed

- `map` a `Mark` sú vo zvislom stĺpci pri pravom okraji obrazovky, väčšie, aby sa dali stlačiť
  bez pozerania na stred. Zapnutý `map` svieti žlto. `Mark` ukazuje číslo posledného stlačenia
  (`Mark 3` = `mark-3` v logu), aby sa dalo zapísať do hárku bez počítania
  ([protokol merania](docs/2026-12-21-protokol-merania-na-fakulte.md)).

### Added

- `frilens_map.py build` berie viac prechodov a postaví z nich jednu spojenú mapu, aj keď sú
  z rôznych relácií ARCore. Prechody spojí obraz (NetVLAD naprieč prechodmi), pózy ARCore
  vyberajú dvojice len vnútri prechodu. Metre a osi dá prvý prechod. Správa ukazuje pri
  ďalších prechodoch, koľko ich snímok sa zaradilo a či ich ARCore s mapou sedí. Na meranie
  z fakulty, kde skončil každý prechod v inej relácii.
- `frilens_map.py place <mapa>` znova nasadí hotovú mapu na ARCore a prepíše jej správu, bez
  výpočtu mapy. Pre mapy postavené pred opravou náklonu.

## [0.4.2-alpha] — nevydané

GoPro HERO13 ako druhá kamera pri mapovaní ([návrh](docs/2026-12-13-navrh-gopro.md)).

### Added

- `poses.csv` v priečinku prechodu: póza ARCore z každého snímku (asi 30 za sekundu), na tých
  istých hodinách a s tým istým posunom o snímok ako `frames.csv`. Slúži na zhodu času
  s GoPro a na pózy jej snímok.
- `frilens_monitor.py live --gopro`: monitor ovláda GoPro HERO13 cez USB (Open GoPro). Pri
  pripojení ju prepne na Pro, PAL, 2,7K 4:3, 100 fps, Linear, HyperSmooth Off a nastavenia
  prečíta späť. Nahrávanie spúšťa a zastavuje s `map`, video stiahne do
  `<prechod>\gopro\` spolu s `gopro.json` (časy telefónu). V stave pribudol riadok GoPro
  a varovania „GoPro nenahráva“, „nedostupná“, prehriatie, miesto a batéria.
- `frilens_gopro.py`: z videa GoPro a `poses.csv` vyrobí prechod `<prechod>-gopro` pre
  `frilens_map.py build`. Zhoda času krížovou koreláciou veľkosti uhlovej rýchlosti
  (gyroskop z GPMF proti ARCore). Po 30 cm alebo 10° vyberie snímok, pri ktorom sa GoPro
  najmenej otáčala, a vytiahne ho cez ffmpeg na grafickej karte.

### Changed

- `map-start` sa pod 1 GB voľného miesta na telefóne odmietne (`map-unavailable; free …`).
- `map-start` počas dopisovania predošlého prechodu sa odmietne (`map-busy`).

### Fixed

- Vypnutie `map` už nezastaví AR až na 5 s, kým sa dopíšu snímky z fronty. `map-stop` sa
  zapíše, keď je zápis naozaj hotový.

## [0.4.1-alpha] — nevydané

Opravy mapovacieho režimu po prvom prechode doma
([predbežné výsledky](docs/2026-12-12-predbezne-vysledky-mapovania.md)).

### Fixed

- **Póza snímky je z toho istého snímku ARCore ako obraz.** Transform kamery v `LateUpdate`
  drží pózu z aktualizácie vstupu, ktorá prebehla pred aktualizáciou ARCore, takže bol o jeden
  snímok kamery starší než obraz z `TryAcquireLatestCpuImage`. Lokalizácia druhého prechodu
  to ukázala ako chybu uhla, ktorá rástla s otáčaním (najlepšia zhoda pri +40 ms: 2,52° → 1,88°).
  Obraz sa teraz získa v jednom snímku a póza sa k nemu prečíta v nasledujúcom.
- Prvá snímka po zapnutí `map` mala pózu (0, 0, 0): snímkuje sa až 0,5 s po obnovení sledovania.
- `capture.json` uvádza vybrané rozlíšenie kamery namiesto `unknown`.
- **Rozlíšenie kamery sa nastaví len raz za beh appky.** `currentConfiguration` na ARCore vracia
  null, takže každé zapnutie `map` ho nastavovalo znova; reštart kamery môže posunúť počiatok
  súradníc ARCore a druhý prechod v tom istom logu by potom nebol v súradniciach prvého.
- Plná fronta zápisu snímok snímku zahodí (`failed`) namiesto toho, aby zastavila hlavné vlákno.
- `frilens_map.py localize` berie otočenie obrazu voči kamere z najlepšej mapy toho istého
  telefónu, nie z mapy, v ktorej hľadá. Ranný prechod v nočnej mape: uhol 1,77° → 0,93°.

### Added

- **Stav telefónu do monitora** raz za sekundu (správa `stat`): batéria a nabíjanie, teplota
  batérie, tepelný stav Androidu, voľné miesto, fps, číslo prechodu a uložené, zlyhané
  a čakajúce snímky. Monitor z nich kreslí stav a grafy, varuje pri slabej batérii, prehrievaní,
  málo mieste a zlyhaných snímkach a po každom prechode zapíše súhrn
  ([návrh vývojárskeho GUI](docs/2026-12-13-navrh-vyvojarskeho-gui.md)).

### Changed

- Snímka sa neurobí pri otáčaní nad **30 °/s** (bolo 60): väčšina snímok vznikala pri
  30 – 60 °/s a boli rozmazané.

## [0.4.0-alpha] — nevydané

Prvá verzia pre mapovanie interiéru telefónom
([ADR 012](docs/decisions/012-poloha-z-obrazu-namiesto-znaciek.md),
[návrh domáceho testu](docs/2026-12-12-navrh-domaceho-testu-mapovania.md)).

### Added

- **Mapovací režim**, tlačidlo `map` vedľa `rec`. Každých 30 cm alebo 10° otočenia uloží snímku
  kamery z ARCore (najviac 1920×1080, JPEG 90) s pózou a intrinzikami do priečinka
  `frilens-…-mapN` vedľa logu: `NNNNN.jpg`, `frames.csv`, `capture.json`. Pri otáčaní nad 60°/s
  snímku odloží, kým sa pohyb nespomalí. Tlačidlo ukazuje počet uložených snímok.
- **Spojenie s monitorom na notebooku** cez USB (`adb reverse`, port 47800): póza 10×
  za sekundu, náhľad 2× za sekundu, body ARCore raz za sekundu a každá snímka. Kým monitor
  nebeží, appka správy ani nestavia.
- Udalosti `map-start …`, `map-stop …; saved N of M; failed K` v hlavnom logu.

### Changed

- Appka si pýta povolenie `INTERNET`. Bez neho Android nepustí ani spojenie na `127.0.0.1`.
- Zmena rozlíšenia kamery pri zapnutí `map` môže na chvíľu prerušiť sledovanie, rovnako ako
  `rec`: zapínať pred prechodom, nie počas neho.

## [0.3.2-alpha] — nevydané

Posledná verzia, ktorá mení zarovnanie zo značiek. Potom sa zmrazí — prečo a za akých podmienok sa
smie otvoriť znova, je v [pláne](docs/2026-09-05-plan-inzinierskeho-projektu.md#zmena-plánu-2026-10-03).

### Fixed

- **Prvé čítanie značky sa do fitu nedostane.** ARCore po zbadaní značky hlási pózu, ktorá je
  pokojná, ale môže byť celá posunutá: v behu `20261003-134724` ležala `M2` 44 cm vedľa pri
  rozptyle 0,3 cm, brána rozptylu ju prepustila a fit potom preskočil o 1,53 m a 3,9°. Burst sa
  teraz začne až keď je značka **ustálená**: sledovaná aspoň 2 s a pohľad kamery na ňu sa od
  prvého zbadania zmenil aspoň o 15°. Uhol, nie čakanie, lebo ARCore opravil `M2` až po pohybe do
  strany. Je to hypotéza z jedného behu; overí ju surový záznam nižšie. Vypína sa poľom
  `m_RequireSettle` na `MarkerAlignment`.

### Added

- **Surový záznam značiek** `frilens-…-markers.csv` vedľa hlavného logu: póza každej sledovanej
  značky a kamery 15× za sekundu, stav sledovania, úsek mapy, ustálenie. Brány na čítanie značiek
  sa tak dajú ladiť doma na nahratých dátach namiesto cesty na fakultu za každú zmenu.
- **Nahrávanie relácie ARCore** tlačidlom `rec` do `frilens-…-recN.mp4`. Nahrávka obsahuje kameru
  a senzory a dá sa prehrať v telefóne. Pri zapnutí aj vypnutí ARCore reláciu na 0,5 – 1 s
  pozastaví, čo log zapíše ako stratu trackingu — zapínať pred zarovnaním. Prehrávanie zatiaľ
  v appke nie je.
- Udalosti `settled M2 after 3.4 s; sweep 17 deg`, `rec-start …`, `rec-stopped …` v hlavnom logu.

### Changed

- **Compact je predvolený a ukazuje riadok zarovnania aj pätičku** (cieľ, `rec`, strop, výška oka).
  Full zakrýval kameru a compact skrýval počet značiek, takže sa nedalo testovať ani v jednom.
- Pri čakaní na ustálenie riadok zarovnania radí `M2 · pohni do strany 8/15°`.

## [0.3.1-alpha] — nevydané

Príprava na terénny test kalibrácie z viacerých značiek
([protokol](docs/2026-09-17-protokol-testu-viacerych-znaciek.md)). V `0.3.0-alpha` by Test E
nemeral to, čo tvrdí, a Test F tiež nie.

### Fixed

- **Pri cieli `any` sa druhá značka do fitu nedostala.** Burst sa robí z jednej značky
  a vyberala sa vždy prvá sledovaná v `trackables` — keď boli v zábere obe, stále tá istá.
  Observácia druhej teda nikdy nevznikla a fit z dvoch značiek nemohol nastať, hoci ich bolo
  vidieť. Test E by trinásťkrát hlásil `1 značka` a meral by staré správanie. Teraz vyhrá
  sledovaná značka s najstaršou alebo chýbajúcou observáciou, takže sa Re-anchor striedajú
  `M1`, `M2`, `M1`… a od druhého je fit z oboch. Rozpracovaný burst si značku drží.
- **Cieľ `M1` / `M2` obmedzuje aj fit, nie len burst.** Inak `target M1` do minúty po pohľade
  na `M2` dal fit z oboch a Test F by nemeral jednu značku, ako hovorí protokol.

### Added

- **Varovania a chyby z Unity idú do CSV** ako udalosti `log-warning …`, `log-error …`,
  `log-exception …`. Zamietnutý fit, zahodený burst či prepnutie značky uprostred burstu sa
  doteraz hlásili len do logcatu, ktorý sa z fakulty bez kábla neprinesie. Opakované hlásenie
  sa zapíše najviac raz za 5 s s počtom.
- **Riadok `aligned on …` hovorí viac:** `root yaw` (kurz ako číslo pre Test E), `inputs`
  (ktoré observácie išli do fitu, s vekom a rozptylom), `seen` (čo ARCore v tej chvíli hlásil
  o každej značke), `burst accepted / rejected-spread`, `gate-rejected <chyba> > <prah>` keď fit
  zamietla brána, `target` a `policy`. `1 značka` sa tak dá rozlíšiť na nevidenú, zamietnutú
  bránou a neprijatú pre rozptyl.
- **Burst neprijatý pre rozptyl nad 2 cm** sa hlási varovaním; doteraz ticho nevstúpil do fitu.
- `tools/frilens_eval.py`: sekcia **Zarovnania** (tabuľka fitov, rozpätia X / Z / kurzu
  a posunov oproti 0.2.2, `baseline` voči pásmu cez `--marker-tape`, okno `--align-window`)
  a **Varovania z appky**.
- `tools/pull-logs.ps1`: stiahne CSV z telefónu cez adb z inštalácie Unity, s `-Logcat`
  aj logcat.

## [0.3.0-alpha] — nevydané

Kurz prekryvu prestal chodiť z natočenia značky. Menšia číslica by klamala: nemení sa detail
zarovnania, mení sa to, z čoho vzniká.

Prečo v [ADR 010](docs/decisions/010-kurz-z-poloh-znaciek-sklon-z-gravitacie.md), ako
v [návrhu](docs/2026-09-09-navrh-kalibracie-viac-znaciek.md).

### Čo to opravuje

Po `0.2.2-alpha` už prekryv sadol do správnej miestnosti a nemal svah, ale **hýbal sa aj keď
sa nehýbal človek**. Trinásť `Re-anchor` za sebou na jednu značku zo stojaceho miesta, za
tridsať sekúnd:

| veličina | rozptyl |
|---|---|
| poloha `AlignmentRoot` v osi X | **7,36 m** |
| kurz | **11,1°** |
| posun medzi dvomi po sebe idúcimi zarovnaniami | 0,1 – 2,5 m |

A dve značky na jednej rovnej stene si odporovali o 2,04 – 2,89 m a 4,2 – 7,3°.

### Added

- **`AlignmentSolver`.** Tuhá transformácia so štyrmi stupňami voľnosti: posun `XYZ` a kurz.
  Berie z každej značky **len polohu**, ktorá je presná na 0,11 – 1,20 cm, a natočenie
  zahadzuje, lebo je presné na jednotky stupňov a je to odchýlka, nie šum.

  Jedna značka degraduje na pôvodné správanie, dve dajú kurz zo spojnice (~0,1° namiesto 5°),
  tri mimo priamky dajú aj zvyšok na každej. Sklon sa nefituje, takže výsledok je vzpriamený
  z konštrukcie a gravitácia sa naň už neaplikuje.

  **Mierka sa nefituje zámerne.** Model by sa inak natiahol tak, aby rozdiel medzi nameranou
  a modelovou vzdialenosťou značiek pohltil — a ten rozdiel je práve to, čo projekt meria.
  Vracia sa ako `baseline`.

- **`MarkerObservations`.** Drží poslednú prijatú observáciu každej značky a zahadzuje ich pri
  relokalizačnom skoku, po strate trackingu a po uplynutí veku. Skok je z toho najdôležitejší:
  pozorovania spred a spoza neho sú v dvoch rôznych mapách a fit cez ne dá pózu, ktorá nepatrí
  ani jednej.

- **Merací a navigačný režim.** Tá istá matematika, iná politika. `OnRequest` rieši len na
  `Re-anchor` a je predvolený, aby sa behy dali porovnávať so staršími. `Continuous` sa
  opravuje sám, kým je značka v zábere, s odstupom 2 s.

- **`AlignmentConfidence` a stlmenie prekryvu.** Z prejdenej dráhy a počtu skokov od zarovnania
  spraví jedno číslo. Po prekročení prahu prekryv **zošedne, nikdy nezmizne** — zmiznutie by
  vyzeralo ako pád aplikácie a zobralo by možnosť pozrieť sa, ako veľmi je vedľa.

- **Log nesie `markers`, `residual`, `baseline` a `correction`.** `correction` je drift
  nazbieraný od predošlého fitu; v navigačnom režime je to jediné miesto, kde sa dá prečítať,
  lebo útek prekryvu sa priebežne maže.

- **`FriLens > Verify Alignment Solver`.** Desať kontrol bez telefónu: návrat známej
  transformácie, znamienko kurzu v ľavotočivom Unity, zvyšok pri dvoch značkách, odmietnutie
  menej než dvoch, tri v priamke, že fit nezavedie sklon, a štyri na bránu observácií.

### Fixed

- **Fit sa zamietne, keď mu model odporuje.** Rozptyl v rámci burstu hrubo zlé čítanie polohy
  neodhalí — ARCore vie tú istú nepohnutú značku ohlásiť o metre inde a pokojne, lebo je to
  sústavná chyba, nie šum. Beh `20260909-134644` má polohu jednej značky rozídenú o **5,02 m**
  pri rozptyloch pod centimetrom.

  Chytí to až porovnanie s modelom, ktorý vzdialenosti medzi značkami pozná: pri dvoch rozdiel
  dĺžok spojnice, pri troch a viac najväčší zvyšok, oboje voči rozpätiu značiek. Nad **25 %**
  rozpätia sa fit zamietne a spadne na jednu značku — horšie zarovnanie, ale vedome horšie,
  nie tiché a ľubovoľne zlé.

- **Zvyšok sa hlási aj pri dvoch značkách.** Sústava je aj tam preurčená: dve značky dávajú
  štyri vodorovné rovnice pre tri neznáme, takže rozdiel dĺžok sa medzi ne rozdelí. Hlásiť
  `-1` zahadzovalo jedinú per-značkovú kontrolu, na ktorej stojí brána vyššie. Log nesie aj
  meno značky, na ktorej ten zvyšok je.

- **Stlmenie prekryvu prepisovalo farbu aj priehľadnosť.** Zápis šedej do `_BaseColor` nahradí
  celú hodnotu, nie ju znásobí, takže priesvitné plochy — nav `a 0,35`, steny `a 0,3` —
  sa stali **nepriehľadne bielymi** a testujúci skončil v zavretej krabici. Presne to, proti
  čomu boli spravené priesvitné. Stlmuje sa už len jas, alfa ostáva materiálu.

- **Číslo úseku trackingu sa nulovalo.** Ako identifikátor sa používalo
  `RelocalisationJumps`, ktoré `RestartFrom` pri každom zarovnaní vynuluje, takže neras­tlo
  monotónne. Postupnosť M1 → skok → M2 → M1 zahodila M2, hoci medzi nimi žiadny skok nebol,
  a fit ticho spadol na jednu značku. Pribudlo `CameraTravel.JumpGeneration`, ktoré je
  totožnosť súradnicovej sústavy, nie meranie, a preto sa nenuluje.

- **`Hide overlay` a `strop` konečne niečo prepínajú.** `DiagnosticsHud` mal v scéne prázdne
  `m_Overlays` a `m_Ceiling = null`, takže obe tlačidlá menili len svoj vlastný vzhľad a žiadny
  renderer nevypli. `Wire Scene` ich odteraz zapája — a `SetArray` v ňom pribudol, lebo pole
  referencií doteraz nemal ako nastaviť.

- **`MaterialPropertyBlock` sa nesmie vyrobiť v inicializátore poľa.** Unity zakazuje volať jeho
  konštruktor z konštruktora `MonoBehaviour` a hodí `UnityException: CreateImpl is not allowed
  to be called from a MonoBehaviour constructor` pri každom vzniku komponentu — takže HUD hádzal
  výnimku ešte pred prvým snímkom. Skompiluje sa to, takže to nechytí ani kompilátor, ani
  overovače; chytilo to až otvorenie scény v editore. Blok vzniká lenivo pri prvom stlmení
  prekryvu.

## [0.2.2-alpha] — nevydané

### Added

- **Sklon prekryvu sa berie z gravitácie, nie zo značky.** Po oprave kotiev v `0.2.1-alpha` už
  prekryv sadol do správnej miestnosti, ale od steny so značkami sa dvíhal a klesal. Log s pózami
  povedal prečo: značka hlási svoju polohu na desatiny centimetra a natočenie na jednotky stupňov.

  Namerané v break roome — „hore" na papieri vyšlo **2,6° až 5,7° od zvislice**, hoci papier visí
  na zvislej stene, a normály **M1 a M2 sa líšili o 8,0°**, hoci sú obe na tej istej rovnej stene
  a musia byť rovnobežné. Ani jedno nie je fyzicky možné; je to zle podmienený smer odhadu pózy
  rovinného terča. A je to **odchýlka, nie šum** — priemerovaním cez burst nezmizne.

  Otočí to celý prekryv okolo osi ležiacej v rovine steny, preto stena so značkami vyzerá dobre
  a všetko priečne k nej stúpa alebo klesá. 4,5° je **0,78 m na desiatich metroch**.

  Session space ARCore je gravitačne zarovnaný z IMU, jeho pitch a roll sú presné na zlomok stupňa
  a nedriftujú, a model je postavený vzpriamene. Značke sa teda verí kurz a poloha a neverí sklon.

  Postaví sa **najkratším otočením**, ktoré dá vlastnú zvislicu rootu na svetovú, takže sa pritom
  nevymyslí žiadny kurz. Poloha sa potom dopočíta nanovo, nie ponechá: kotva sedí v modeli metre
  od rootu, takže otočenie rootu by ju odhodilo zo značky. Prepočet ju vráti presne na **nameranú
  polohu** — na tú polovicu merania, ktorá stojí za dôveru.

  Prepínač `Level with gravity` na `MarkerAlignment`, zapnutý. Vypnutý meria surovú odpoveď značky.

- **Udalosť `aligned on …` hlási `levelled N.NN deg`.** O koľko gravitácia zarovnanie postavila —
  čo je chyba sklonu značky odčítaná priamo. Korekcia tým zároveň meria to, čo opravuje.

## [0.2.1-alpha] — nevydané

Diagnostický build. Prekryv na fakulte sadol úplne vedľa, hoci zarovnanie bolo čisté
(`0,03 cm / 0,874°`), tracking neprerušený a značky nalepené v správnej výške. Tri hypotézy
padli za sebou, lebo log nenesie to jediné, čím sa dajú rozlíšiť: **pózu, ktorú ARCore
o značke ohlásil, a pózu, ktorú z nej dostal `AlignmentRoot`**.

### Added

- **Udalosť `aligned on …` nesie obe pózy.** Za menom značky pribudlo `img pos/up/fwd`
  a `root pos/up/fwd` v súradniciach session. Bez toho sa zle umiestnený prekryv nedá odlíšiť
  od zle prečítanej orientácie značky, a tie dve potrebujú opačnú opravu.

  Zapisujú sa **bázové vektory, nie euler uhly**: euler sa spätne číta až keď sa k nemu dodá
  poradie a konvencia, tri osi netreba vykladať. Otázka, na ktorú odpovedajú, je, ktorou osou
  sledovaného obrázka vychádza normála plochy — a práve to je jediný článok reťazca, ktorý bol
  nastavený podľa autorského pravidla XR Simulation, nie podľa providera bežiaceho na telefóne
  ([plán zamerania](docs/2026-09-09-plan-zamerania-znacky.md) to o sebe hovorí sám).

  Na zvislej stene sa tie dve možnosti nedajú zameniť: „hore" na papieri je zvislé, takže tá
  z dvojice `img up` / `img fwd`, ktorá vyjde blízko `(0 1 0)`, mieri po stene nahor a druhá je
  normála. Jeden sken to rozhodne.

  Formátuje sa cez `InvariantCulture` — telefón píše desatinnú čiarku a log je CSV.

### Fixed

- **Kotvy značiek mali normálu opačne, prekryv bol o 180° po Y.** AR Foundation kladie normálu
  plochy sledovaného obrázka po jeho **`+Y`**; kotvy boli postavené s `−Y` von z papiera. Tie
  dve pózy sa líšia o otočenie o 180° okolo osi „hore na papieri", a tá je na zvislej stene
  zvislá — takže sa chyba prejaví ako celá mapa otočená o 180° dokola. Stena, ktorá má byť pred
  testujúcim, skončí za ním.

  `MarkerAnchor_M1` aj `MarkerAnchor_M2` z eulerov `(270, 90, 0)` na `(270, 270, 0)`, čiže
  `+Y → (1, 0, 0)` von do miestnosti a `+Z → (0, 1, 0)` hore po stene. Kontrolné dosky si
  podržali svetovú pózu, aby ďalej sadali na vytlačenú značku.

  Chyba prežila, lebo konvencia bola odčítaná zo **simulačného providera** — a v Editore beží
  práve ten, takže sa v ňom prejaviť nemohla. Poznámka o tom je priamo v
  [pláne zamerania](docs/2026-09-09-plan-zamerania-znacky.md); ten text treba opraviť.

## [0.2.0-alpha] — nevydané

Steny a stropy. Od tejto verzie sa pracuje na tom, aby model vedel viac než kadiaľ sa dá
prejsť — a aby sa tá znalosť dala použiť na korekciu polohy (fáza 7,
[ADR 007](docs/decisions/007-vyuzitie-modelu-na-lokalizaciu.md)).

Prvý krok je extraktor stien z **hraničných hrán navmeshu**: hrana patriaca jedinému
trojuholníku je stena, a dvere v nich zostanú otvorené samy, lebo cez ne sieť pokračuje.
Modelovať sa nemusí nič ([analýza](docs/2026-09-04-analyza-geometrie-a-stien.md)).

**Rozhodlo sa samo:** 2026-09-09 pribudli do `navmesh.blend` steny a stropy, pomenované po
miestnostiach vedľa nav polygónov — `ra000_corridor_1_nav_1` vedľa `_wall_1` a `_ceiling_1`.
Sú z toho istého skenu, takže s nav plochami súhlasia z podstaty. **Odvodzovanie z hraničných
hrán tým odpadá**; malo by zmysel len tam, kde sken nie je.

### Added

- **Extraktor vie steny a stropy.** Ten istý postup ako pri nav plochách, len iný token —
  `_wall_`, `_ceiling_`. Každý druh je samostatný mesh asset a samostatný renderer, lebo sa
  zapínajú nezávisle. Dávka cez všetky podlažia vygeneruje 27 assetov.

- **Prekryv prehodený na `rc0`.** Break room, kde sa bude zameriavať prvá značka, je na tomto
  podlaží; v scéne bolo `ra0` a značka by sa zamerala do plochy, ktorá sa nekreslí.
  `MeshCollider` pre disky prepnutý spolu s ním, inak by sa podlaha modelu pýtala starého meshu.

- **Steny sú priesvitné.** Nepriehľadná stena zavrie testujúceho do krabice a schová práve tú
  plochu, voči ktorej sa prekryv posudzuje — celé porovnanie je „sedí nakreslená stena na
  skutočnej", a to potrebuje vidieť obe naraz.

- **Stropy majú vlastný prepínač a sú štandardne vypnuté.** Sú jediná časť, ktorá dokáže zakryť
  celú obrazovku. `Hide overlay` prepína podlahu a steny, tlačidlo `strop` v pätičke samostatne
  strop — a ten sa zobrazí len vtedy, keď je zapnutý prekryv **aj** strop, takže skrytie
  a odkrytie prekryvu nikomu potichu nezapne strop, ktorý si vypol.

- **Výber značky v HUD.** Tlačidlo v pätičke prepína `any → M1 → M2 → any`. Zarovnáva sa vždy
  z jednej značky a obe v break roome sa zmestia do záberu naraz, takže bez výberu by nebolo
  známe, z ktorej dané zarovnanie vzniklo — a práve rozdiel medzi zarovnaním z M1 a z M2 je to
  meranie, kvôli ktorému sú tam dve. Riadok `Alignment` odteraz začína menom značky, riadok
  `Marker` hovorí, ktorá je v zábere alebo ktorá sa hľadá.

- **Stĺpec `marker` v CSV.** Meno značky, z ktorej je prekryv práve zarovnaný, v každom riadku,
  nielen v udalosti. Dve zarovnania v jednom behu sú celý zmysel druhej značky a ich riadky by
  sa inak museli rozlišovať ručným ťahaním hodnoty z udalostného riadku dopredu.

### Fixed

- **Zarovnanie sa už nedá poskladať z dvoch značiek naraz.** Burst si po prvej vzorke zapamätá,
  ktorej značke patrí; ak sa medzitým objaví druhá, začne odznova na nej. Predtým sa vzorky
  z oboch spriemerovali a výsledkom bola poloha, ktorá nepatrí ani jednej z nich. S jednou
  zameranou značkou to nastať nemohlo, s dvomi na jednej stene je to bežná situácia.

- **Sledovaná značka sa vyberá podľa toho, ktorá sa práve sleduje.** Obrázok, ktorý ARCore raz
  videl, zostáva v `trackables` do konca session so stavom `Limited`, takže výber prvého
  nájdeného zamkol HUD na značku na druhom konci miestnosti a burst sa nikdy nenaplnil.

- **Knižnica značiek brala aj obrázky z dokumentácie.** `FindAssets("t:Texture2D")` v priečinku
  značiek našiel aj `ako-merat-znacku.png` a dva pôdorysy a pridal ich ako referenčné obrázky
  s rozmerom 18 cm. Filtruje sa na `frilens-*`.

- **Okno knižnice hovorilo merať zlú linku.** Text pýtal rozmer čierneho rámčeka; knižnica
  pritom deklaruje rozmer **celého súboru**, teda vonkajší tenký obrys. Rozdiel je 9 %
  a prejaví sa ako 9 % chyba mierky celého prekryvu, na ktorú nič na obrazovke neupozorní.
  Predvolená hodnota je odteraz 0,18 m.

- **`verified` už neklame počas straty trackingu.** Strata sa počítala až pri obnove, takže
  celý čas naslepo — teda presne to okno, kvôli ktorému príznak existuje — mal každý riadok
  `verified=1`. A strata, ktorá sa nikdy neskončí, sa nezapočítala vôbec. Počíta sa teraz hneď,
  ako prekročí prah 0,3 s. Udalosť `tracking-lost` sa tým zároveň stala symetrickou
  s `tracking-regained`: krátke výpadky nezapíšu ani jednu.

- **Disk, ktorý zanikne počas kotvenia, po sebe nenechá kotvu.** `FloorProbe` kotvu vytvorenú
  medzitým odstráni, rovnako ako to už robil `AnchoredRoot`.

- **`SceneWiring` bez varovaní.** Sedem volaní `FindFirstObjectByType` prešlo na
  `FindAnyObjectByType`; obe hľadajú jeden výskyt, ale prvé je deprecated pre závislosť na
  poradí instance ID.

### Vyhodnocovacie skripty

`tools/frilens_eval.py` číta session logy a počíta z nich to, čo sa doteraz rátalo ručne:
vzdialenosť proti pásmu, veľkosť a **zvislú zložku** relokalizačných skokov, epizódy strát
trackingu spolu so skokmi v minúte po obnove, a medzeru medzi podlahou modelu a meranou výškou.
Výstup je markdown, takže ide rovno do `docs/`. Metriky bežia na čistej štandardnej knižnici,
grafy potrebujú `matplotlib` a sú voliteľné.

Tri veci sú v ňom naschvál: prechody a státie sa priemerujú zvlášť (priemer cez oboje dal na
testovacích dátach −44,6 % namiesto −3,0 %), kumulatívne počítadlá sa sčítavajú po riadkoch,
lebo zosúladenie ich reštartuje, a skoky sa po strate zbierajú celú minútu, lebo pätnásťsekundové
zakrytie v behu `001103` nevyvolalo jeden skok, ale tri rastúce.

`--selftest` overuje 23 metrík proti logu so známymi odpoveďami, vrátane starých súborov
s desatinnou čiarkou v menovke udalosti. Podrobnosti v [`tools/README.md`](tools/README.md).

Balík 1.3 [plánu](docs/2026-09-05-plan-inzinierskeho-projektu.md).

### Rozsah projektu sa rozšíril

FriLens sa stáva **inžinierskym projektom na tri semestre**: lokalizácia voči modelu budovy,
navigácia k miestnostiam a hra na deň otvorených dverí. Meranie sa nezrušilo — diagnostický HUD,
CSV telemetria a vypínateľné korekčné režimy zostávajú natrvalo a sú tým, čím sa práca obhajuje.
Herné stanovište je zároveň zameraná značka, takže hra a meranie sú tá istá vec.

Dôvody a obmedzenia v [ADR 008](docs/decisions/008-rozsirenie-rozsahu-na-navigaciu-a-hru.md),
rozpis práce v [pláne inžinierskeho projektu](docs/2026-09-05-plan-inzinierskeho-projektu.md).
Veta „Nie navigačná appka. Nie prekryv miestností." z hlavičky dokumentácie tým prestáva platiť.

### Fixed
- **Značka nemala merateľný vonkajší obrys.** Knižnica referenčných obrázkov deklaruje fyzický
  rozmer *celého obrázka*, nie vzoru v ňom. Hranica obrázka bola biela, takže na bielom papieri
  nebolo čo priložiť k pravítku — a inštrukcia „odmeraj čierny rám" bola navyše nesprávna: rám
  má 928 z 1024 pixelov, takže by z nej vyšla **desaťpercentná chyba v mierke celého prekryvu**.
  Zarovnanie by pritom vyzeralo čisto a rozptyl vzoriek malý.

  Značky majú teraz tenkú linku úplne na kraji obrázka a inštrukciu vytlačenú priamo na sebe.
  Merať treba obe strany: ak sa líšia, tlačiareň škálovala nerovnomerne a značka sa ako
  metrická referencia použiť nedá.

## [0.1.8-alpha] — 2026-09-04

**Otestované v teréne bez pripomienok.** Posledná verzia vetvy 0.1.x.


### Audit pred 0.2.0

Prechod cez všetko, čo sa nazbieralo — tlačidlá, riadky, log, mŕtvy kód, dokumentácia.

#### Tlačidlá a riadky

- **`Re-anchor` vyzeralo pripravené a nefungovalo.** Knižnica referenčných obrázkov je prázdna,
  takže ARCore nemal čo rozpoznať: stlačenie nenazbieralo ani jednu vzorku a po dvoch sekundách
  vypršalo. To sa číta ako pokazené zarovnanie, nie ako chýbajúca značka. Tlačidlo je teraz
  vypnuté s dôvodom — `no markers yet`, respektíve `no AR session`.

- **Riadok `From marker` meral od miesta, kde sa začalo počítať, nie od značky.** Žiadna značka
  neexistuje, takže názov klamal o tom, čo číslo znamená. Volá sa `From start`, kým nie je
  zarovnané, a `From marker` až potom.

- **Číslo pod prejdenou vzdialenosťou znamená niečo iné podľa zdroja diskov** — `floor ±N cm`
  pri režime výšky, `model ±N cm` na navmeshi. Doteraz sa obe volali rovnako.

#### Logovanie

- **Prvý riadok nesie verziu appky.** CSV čítané o mesiac sa dalo datovať len hádaním, ktoré
  stĺpce má — a význam stĺpcov sa v tomto projekte menil takmer každou verziou.

- **Strata a obnova trackingu majú vlastné udalosti**: `tracking-lost <dôvod>`
  a `tracking-regained after N s; was <dôvod>`. Stav bol v stĺpci štyrikrát za sekundu, ale
  hľadať v tisícke riadkov moment, kde sa hodnota zmenila, je spôsob, ako stratu prehliadnuť.

  Dôvod sa priebežne obnovuje, kým je session dole: v snímku, keď tracking vypadne, je ešte
  `None` — ARCore príde na to prečo až o snímok či dva neskôr.

- **Nové stĺpce:** `overlay_anchored`, `probes`, `eye_m`. Posledný preto, že výška sa dá meniť
  počas behu a bez nej sa údaj o diskoch spätne nedá zreprodukovať.

- Logger číta tieto veci priamo, nie cez HUD, takže sa zapisujú aj keby sa HUD nepostavil.

#### Kód

- **Zmazaných sedem mŕtvych členov**: `FloorProbe.Dropped`, `AnchoredRoot.Anchored` a `.Root`,
  `CameraTravel.ResampleStepMeters`, `FloorProbe.WorstOffsetMeters` a `.FloorKnown`,
  `TrackingContinuity.SecondsSinceLoss`. Žiadny z nich nemal odberateľa ani čitateľa.

- **`ProvisionalPlacement.m_EyeHeightMeters` premenované na `m_CameraHeightMeters`.** Rovnaké
  meno v dvoch komponentoch s inou hodnotou aj iným významom — jeden je držanie telefónu pri
  štarte appky, druhý pri mierení na podlahu.

- `Wire Scene` prepíše výšku diskov, **len keď v nej ešte je pôvodný odhad 1,70 m**, aby
  nezmazal hodnotu, ktorú niekto medzitým doladil.

#### Dokumentácia

- Protokol má úplný zoznam stĺpcov aj udalostí a hovorí, kedy sú čísla o podlahe bezcenné —
  po relokalizácii, ktorá podľa behu `174812` nesie metrovú zvislú zložku.
- Hlavičky dokumentov aktualizované, postup nového buildu doplnený o `Wire Scene`.

### Namerané na 0.1.7-alpha

Beh `174812`, 466 s, 195 m. Kladenie na navmesh funguje — šesť z deviatich diskov padlo na
podlahu modelu. Celé vo [výsledkoch](docs/2026-09-04-vysledky-baseline.md).

**Relokalizácie sú aj zvislé.** `cam_y` skončil skoro tri metre pod štartom a sedí to na
skokoch: 6,86 m so zmenou výšky **+2,48 m**, 9,89 m s **+2,15 m**, 8,32 m s **−1,82 m**.
Doteraz sa merala len dĺžka skoku a to, že podstatná časť je zvislá, nebolo vidieť.

Znamená to, že disk položený pred relokalizáciou po nej pláva alebo sa zarezáva o desiatky
centimetrov až metre — nie preto, že by bol zle položený. A že zvislá zhoda modelu s budovou je
po relokalizácii bezcenná, kým sa neprezarovná na značke.

**Zarovnanie musí pokrývať celú trasu.** Tri disky spadli späť na meranú výšku, lebo testujúci
vyšiel mimo pôdorysu provizórne položeného meshu. Inak časť behu meria niečo iné než zvyšok.

### Fixed

- **`floor offset` sa logoval aj pri navmesh diskoch, kde neznamená nič.** Hlásil `0.0 cm`, kým
  nebola uzamknutá výška, a po nej zmes dvoch referencií — `probe-7` z toho behu hlásil 56,3 cm,
  čo vyzeralo ako meranie a nebolo ním.

  Pri navmeshi sa teraz hlási **o koľko leží podlaha modelu nižšie než tá, ktorú implikuje meraná
  výška**. To je porovnanie modelu s realitou v jednom čísle, lebo meraná výška je nezávislá
  referencia — pásmo, nie ARCore.

## [0.1.7-alpha] — 2026-09-04

Prvý beh s diskami dopadol dobre — kotvy prežili zakrytie kamery aj osemmetrovú prechádzku
a disk zostal na mieste. Ukázali sa dve veci, obe v [výsledkoch](docs/2026-09-04-vysledky-baseline.md).

### Added

- **Disky sa kladú na navmesh, keď je pod telefónom.** To je režim pre test na fakulte: disk
  potom leží tam, kde **model** tvrdí, že je podlaha, takže pohľad na to, či sedí na skutočnej
  podlahe, je porovnanie modelu s realitou — po jednom štvorčeku naraz. Presne otázka, na ktorú
  je celý projekt.

  Bez zarovnaného meshu pod telefónom sa použije meraná výška, čo je každý beh, kým nie sú
  značky zamerané. Vtedy sa meria tracker, nie model. **Ktorý zdroj disk položil, je v logu**
  (`via navmesh` / `via height`) aj na obrazovke — sú to dve rôzne merania a zameniť ich by
  znamenalo napísať do práce nesprávnu vetu.

  Detekcia rovín zostáva mimo hry: išla preč vo fáze 2, lebo kreslila štvorce po tej istej
  podlahe, ktorej hranu má test čítať, a pýtať sa jej „kde je podlaha" by znamenalo overovať
  odpoveď ARCore odpoveďou ARCore.

### Changed

- **Výška pri kladení je 1,25 m, nie 1,70.** Pôvodná hodnota bola odhad „telefón v úrovni očí";
  odmeraná hodnota v okamihu kladenia je 1,25 m, lebo telefón sa pri mierení na podlahu drží
  nižšie. `FriLens > Wire Scene` ju do scény zapíše — default v zdroji sa na komponent, ktorý
  už v scéne existuje, nevzťahuje.

### Fixed

- **Disky sa kládli pod podlahu, takže sa pri vzdialení zdanlivo približovali.** Disk sa kládol
  vždy 1,70 m pod kameru, lenže telefón sa pri mierení na podlahu **znižuje** — log ukazuje
  kameru 42 cm pod tým, kde bola pri štarte. Disk teda skončil 42 cm pod podlahou, a bod pod
  podlahou sa z diaľky premieta nižšie než skutočná podlaha, teda bližšie k pozorovateľovi.

  Chyba je pomerová, `h / (h + Δ)`, čo pri 1,28 a 0,42 m znamená, že disk na 8 m vyzerá byť na
  6 m. Vodorovne sa neprejaví a priamo nad diskom ju nevidno — preto to pôsobilo ako zle
  počítaný uhol.

  **Podlaha sa teraz uzamkne pri prvom disku** a všetky ďalšie sa kladú na ňu, nech je telefón
  držaný akokoľvek. Pribudlo aj `floor ±N cm` pod prejdenou vzdialenosťou: rozdiel medzi
  uzamknutou podlahou a tou, ktorú kamera implikuje práve teraz.

- **Výška sa dá doladiť priamo v appke**, krok 1 cm, v pätičke vedľa stavu logu. Chyba, ktorú
  to opravuje, je pri nohách neviditeľná a prejaví sa až na diaľku, takže ladiť sa dá jedine
  v teréne — chôdzou od disku, nie pohľadom pod seba.

- **Udalosti v CSV sa rozbíjali na slovenskom telefóne.** `probe-1 eye 1` namiesto celej
  menovky: desatinné číslo sa formátovalo v lokálnej kultúre, takže „1,70" obsahovalo čiarku
  a tá rozsekla stĺpec. Volajúci teraz používa invariantnú kultúru a `SessionLogger` čiarky
  z každej menovky zahadzuje.

## [0.1.6-alpha] — 2026-09-04

### Namerané na 0.1.5-alpha

Prvý beh podľa protokolu, Redmi Note 10 Pro, 465 s. Celé
vo [výsledkoch baseline](docs/2026-09-04-vysledky-baseline.md).

**Vzdialenosť sedí.** Štyri prechody odmeraného osemmetrového úseku bez skokov a strát dali
priemer **7,78 m, teda −2,7 %**, pri rozptyle 0,38 m. `raw` bolo pritom len +1,7 % nad pásmom —
teda pri pokojne držanom telefóne sa obe čísla takmer zhodujú. **Filter nezahadzuje skutočný
signál**; tých +42 % z behu `001103` bola manipulácia, nie algoritmus.

**Zakrytie kamery je horšie, než ADR 006 predpokladal.** Pätnásťsekundové zakrytie vyvolalo
skoky **13,36 · 21,56 · 35,68 m**, ktoré prichádzali ešte minútu po obnove trackingu a **rástli**.
To nie je relokalizácia opravujúca smerom k pravde, ale tracker hľadajúci niť vo vlastnej
poškodenej mape. Krátke zakrytia (5,6 a 8,0 s) dopadli podstatne miernejšie, takže hranica leží
niekde medzi ôsmimi a pätnástimi sekundami.

Filter skokov po zmene v 0.1.5-alpha **nerobí falošné poplachy**: osemnásť skokov, najmenší
1,55 m, žiadny pod meter. A `origin_anchored = 1` je prvé potvrdenie, že kotvenie na `ARAnchor`
na zariadení beží.

### Added

- **Tlačidlo `Drop` položí disk na podlahu pod telefón.** Drift test, ktorý **nepotrebuje
  vytlačenú značku**: polož disk, odfoť, prejdi sto metrov, vráť sa a pozri, o koľko je vedľa.
  Disky sú kotvené na `ARAnchor`, takže sa neposúvajú spolu s driftom — sú to pevné body, voči
  ktorým ho vidno.

  Výška podlahy pochádza od testujúceho, nie z detekcie rovín. Detekcia rovín išla preč vo
  fáze 2, lebo kreslila štvorce po tej istej podlahe, ktorej hranu má test čítať, a vrátiť ju
  kvôli otázke „kde je podlaha" by znamenalo merať odpoveď ARCore pomocou ARCore. Človek, ktorý
  vie, aký je vysoký, je nezávislá referencia.

  Na rovnej podlahe majú všetky disky ležať v rovnakej výške, takže rozptyl medzi nimi je
  zvislá chyba nazbieraná medzi položeniami. Ukazuje sa pod prejdenou vzdialenosťou ako
  `N probes ±M cm`. Postup je [test D v protokole](docs/2026-09-04-protokol-baseline-testu.md).

- **Kompaktný režim HUD-u.** Tlačidlo `compact` v hlavičke zloží panel na jediný riadok —
  zostane režim, prejdená vzdialenosť a tlačidlá, teda tri veci potrebné pri chôdzi. Zvyšok
  ustúpi kamere, ktorá je koniec koncov to, čo sa posudzuje.

  **Výnimka:** keď je meranie neoverené po strate trackingu, riadok `Alignment` sa vráti na
  obrazovku aj v kompakte. Kompakt inak skrýva práve ten riadok, ktorý nesie `unverified` —
  a to je varovanie, ktoré existuje preto, že zlyhaná relokalizácia je inak tichá. Schovať ho
  práve v režime, v ktorom sa chodí, by ho umiestnilo tam, kde ho nikto nikdy neuvidí.

- **Celý HUD je menší.** Referenčné rozlíšenie 430 → 470 a k tomu menšie tlačidlá (64 → 54 px),
  písma a odsadenia riadkov. Po zmenšení v 0.1.4-alpha bol stále priveľký.

- **Značky existujú.** `Assets/_Game/AR/Markers/frilens-M1..M4.png`, 1024 × 1024, vygenerované
  a nie prevzaté: ARCore hodnotí hustotu hrán, kontrast a neopakovateľnosť vzoru, na čo je logo
  zlé. Prvý pokus mal veľké čierne plochy — tie nenesú žiadne features, takže vzor je teraz
  hustý, z malých tvarov a s vyváženými tónmi.

  Štyri, každá s vlastným seedom. ARCore ich musí od seba odlíšiť, inak by prezarovnanie pri M3
  posadilo prekryv na zameranú pózu M1. Vľavo hore je nesymetrická rohová značka na ručné
  zarovnanie pri lepení; zároveň znemožňuje, aby vzor sadol sám na seba otočený o 90°.

- **`FriLens > Marker Library`** naplní knižnicu obrázkov z tých PNG, nastaví ich ako readable
  a zadá fyzický rozmer. Rozmer sa zadáva na jednom mieste s vysvetlením prečo: je to jediné
  číslo v celom teste, ktoré potichu škáluje každý výsledok. Značka deklarovaná ako 20 cm
  a vytlačená na 18 cm robí prekryv o desatinu väčší všade a na obrazovke to nie je vidieť —
  zarovnanie vyzerá čisto a rozptyl vzoriek je malý.

### Fixed

- **Rada pri `InsufficientLight` posielala nesprávnym smerom.** Dlaň na objektíve hlási ten istý
  stav ako tmavá chodba — v behu z toho boli tri prípady. „Too dark here, find more light" je
  pri zakrytej kamere nezmysel, tak riadok teraz pokrýva obe príčiny.


## [0.1.5-alpha] — 2026-09-04

Prvý beh na 0.1.4-alpha, Redmi Note 10 Pro, 298 sekúnd. Prekryv bolo konečne vidieť
a tlačidlo na jeho skrytie sa použilo štyrikrát. Prevzorkovanie funguje. Filter skokov nie.

### Namerané

| | |
|---|---:|
| walked | 105,94 m |
| path_raw | 150,23 m |
| nafúknutie | **+42 %** |
| skoky | 69 (43,29 m) |

Najčistejší úsek behu — 44,9 s súvislej chôdze bez jediného skoku — dáva **walked 16,79 m
oproti raw 20,46 m, teda +22 %**. To je najlepší odhad samotného skreslenia, aký zatiaľ máme:
bez relokalizácií, bez manipulácie, len chôdza s telefónom v ruke.

Celých 42 % za beh je viac, lebo súčasťou behu bolo aj státie, mierenie a stláčanie tlačidiel.

### Fixed

- **Filter skokov označoval kroky za relokalizácie aj po oprave v 0.1.4-alpha.** Tá oprava
  fungovala len keď človek stojí. Delil som časom od poslednej zmeny pózy, lenže ten čas sa
  resetuje pri každom posune nad 4 mm — a pri chôdzi sa póza hýbe každý snímok, takže delič
  bol zase jeden snímok.

  Beh to ukázal ako učebnicový príklad. Skoky sa rozpadli na dve skupiny s medzerou medzi nimi:

  | | počet | spolu |
  |---|---:|---:|
  | ≥ 1 m — od 1,13 do 6,71 m | 10 | 31,61 m |
  | < 1 m — 59× medzi 0,19 a 0,93 m | 59 | 11,68 m |

  Tých 59 sú kroky. Absolútny strop na jeden meter trafil všetkých desať skutočných a ani
  jeden falošný, takže **rýchlostný test je preč**. Nedal sa spraviť správne: čas, za ktorý
  sa krok stal, sa z vykresľovacej slučky zmerať nedá, lebo ARCore dodáva pózy vlastným
  tempom. Cena je, že relokalizácia kratšia než meter sa započíta ako chôdza — čo stojí menej
  než meter na stometrovej dráhe.

### Added

- **Prekryv aj `Origin` sú kotvené na `ARAnchor`.** ARCore pri relokalizácii posúva anchory tak,
  aby zostali na tom istom fyzickom mieste; obyčajné súradnice v `Transform` neposunie, o tých
  nevie. Držali sme oboje ako obyčajné súradnice, takže prekryv zostal zle práve vtedy, keď sa
  tracker trafil.

  Pri `Origin` to bolo vidieť v číslach: bez kotvy som ho pri každom skoku posúval ručne a za
  beh `001103` sa nazbieralo **43 m takých posunov naprieč 69 skokmi**. Riadok `From marker` na
  konci hlásil 1,94 m a neznamenal nič.

  Nový `AnchoredRoot` položí koreň na pózu okamžite a kotvu pripojí hneď, ako ju ARCore vytvorí.
  Keď kotvenie zlyhá, appka beží ďalej s pôvodným správaním a povie to. Do scény pribudol
  `ARAnchorManager`, ktorý tam dovtedy nebol.

- **Po strate trackingu appka priznáva, že nemeria.** `TrackingContinuity` počíta straty a čas
  naslepo od posledného zarovnania. Kým nejaká visí, riadok `Alignment` hlási
  `unverified · N losses M s` a v CSV je `verified = 0`. Vyčistí to jedine zarovnanie na značke.

  Dôvod je v tom, že **zlyhaná relokalizácia je tichá**. Úspešnú zmerať vieme — je to skok
  a filter ju chytí. Pri neúspešnej nenastane skok vôbec: póza plynulo pokračuje z nesprávneho
  miesta a na obrazovke to vyzerá presne ako drift, teda ako to, čo má test merať. Z logu sa
  „model je nepresný" a „ARCore sa nezotavil" doteraz odlíšiť nedalo.

  Zlyhanie tým nedetegujeme. Označíme okno, v ktorom mohlo nastať, čo je maximum, ktoré sa
  z pózy dá poctivo povedať. Rozbor v
  [ADR 006](docs/decisions/006-kotvenie-a-strata-trackingu.md).

- **CSV má štyri nové stĺpce:** `blind_s`, `losses`, `verified`, `origin_anchored`.

### Zmena metodiky

Značka nie je len začiatok merania, je to **liek na stratu trackingu** — jediná vec, ktorá
nezávisí od mapy ARCore. Preto ich má byť **viac, rozmiestnených po trase**: najhoršia možná
chyba je potom ohraničená úsekom medzi dvomi značkami, nie dĺžkou celého behu. Fáza 3a sa mení
z „vytlačiť značku" na „vytlačiť značky a rozmiestniť ich".

## [0.1.4-alpha] — 2026-09-04

Prvé tri behy na Redmi Note 10 Pro s 0.1.3. Tracking funguje, prejdená vzdialenosť sa počíta
— **84,4 m za 195 sekúnd** v najdlhšom behu. Ale filter skokov robil falošné poplachy a samotné
meranie dráhy stálo na metóde, ktorá číslo systematicky nafukuje.

### Changed

- **Prejdená vzdialenosť sa už nesčítava snímok po snímku.** Poloha sa najprv vyhladí
  a segment sa pripočíta až vtedy, keď sa vyhladená poloha vzdiali o 0,30 m od naposledy
  podržaného bodu. Mávanie telefónom v stoji kmitá okolo stojacej strednej hodnoty, takže ho
  filter utlmí a prah zahodí; chôdza strednú hodnotu posúva a prejde.

  Nie je to kozmetika. Sčítavanie každého snímku je z definície správne a **systematicky
  nadhodnocuje**, lebo šum sa pri sčítavaní absolútnych hodnôt nikdy nevykráti. Pri GPS
  záznamoch trajektórií je to zmerané na jednotky percent pri bežnom vzorkovaní a až dvadsať
  percent pri najhustejšom. U nás k šumu pribúda ruka. Rozbor v
  [ADR 005](docs/decisions/005-ako-merat-prejdenu-vzdialenost.md).

- **Filter má vlastný test.** `PathResampler` je oddelený od `CameraTravel` a čas dostáva ako
  argument, takže sa dá pustiť na vymyslených dráhach so známou dĺžkou —
  `FriLens > Verify Travel Filter`. Ladiť ho na chodbe a vyhlásiť za dobrý by bolo dookola.

  Dvadsať metrov chôdze s dvomi centimetrami šumu vyjde raw ako **30,74 m**, teda o 54 % viac,
  a pri 30 fps ako 22,96 m. Prevzorkované je to v oboch prípadoch 19,5 m. Státie s mávaním
  1 Hz ±25 cm dá raw 20 m a prevzorkovane **0,00 m**.

  **Čísla z behov pred touto verziou sú raw.** Filter pustený spätne na uložené pózy z tých
  istých logov:

  | beh | trvanie | appka hlásila | prevzorkované z CSV |
  |---|---:|---:|---:|
  | 214544 | 138 s | — | 65,40 m |
  | 225741 | 191 s | 84,35 m | **65,25 m** |
  | 230108 | 38 s | 19,78 m | 13,34 m |

  Rekonštrukcia je hrubá — v CSV sú pózy štyrikrát za sekundu, kým na telefóne filter beží na
  snímkovej frekvencii — ale smer aj rád sú jednoznačné. **Tabuľka „namerané v behu 225741"
  nižšie je preto tiež raw** a skutočné úseky boli kratšie.

- **Do CSV pribudol stĺpec `path_raw_m`** — pôvodný súčet bez filtrovania, hneď vedľa
  `walked_m`. Na obrazovke je pod veľkým číslom drobné `raw`. Rozdiel medzi tými dvomi je
  presne tá ruka a ten šum, ktoré sa doteraz vykazovali ako chôdza.

- **Riadok `Tracking` hovorí, čo robiť, nie ako sa volá porucha.** `ExcessiveMotion` je teraz
  „move the phone more slowly", `InsufficientFeatures` „point at a wall with more detail".
  Je to odporúčanie priamo z dokumentácie ARCore a tu má váhu navyše: každý taký stav končí
  relokalizáciou, a relokalizácia je ten metrový skok overlayu.

  Tým sa vysvetľuje aj pozorovanie „agresívnejším mávaním sa gyroskop rozladil o meter".
  Gyroskop sa nerozladil. ARCore stratil tracking na `ExcessiveMotion` a relokalizoval sa —
  sú to tie isté metrové skoky, ktoré v logu behu `225741` sedia na 1,46 · 3,36 · 1,80 · 1,70 m.

- **UI je menšie.** Referenčné rozlíšenie panelu 360×780 → 430×930, čo celý HUD zmenší
  približne o šestinu.

### Fixed

- **Overlay nebolo vidieť, takže „Hide overlay" nemalo čo skryť.** Model má 80 m a leží desiatky
  metrov od počiatku sveta, kým AR session svoj svet vždy začína pri kamere. Bez značky tak
  overlay ostal 19 m nabok a 5 m nad hlavou — a `far clip plane` bola 20 m. Nikto ho nikdy
  nevidel; tlačidlo pritom fungovalo celý čas.

  Dve opravy: far plane na 120 m a `ProvisionalPlacement`, ktorý pri chýbajúcej značke položí
  podlahu modelu pod kameru. **Nie je to zarovnanie a nemeria to nič** — je to na to, aby sa
  dalo overiť, že sa overlay kreslí, dá skryť a že pri chôdzi ujde. Riadok `Alignment` to
  priznáva textom „dropped, not measured".

- **Riadky `Marker` a `Alignment` sa nedali prečítať.** Hodnota „none" vyzerala ako prázdno.
  Teraz je tam „waiting for marker", respektíve „dropped, not measured" — teda čo daný stav
  znamená pre dôveryhodnosť toho, čo je na obrazovke.

- **`far clip plane` bola 20 m na oboch kamerách.** Aj po správnom zarovnaní by sa z 80-metrovej
  chodby kreslila len štvrtina.

- **Filter skokov označoval bežnú chôdzu za relokalizáciu.** Medzi 65. a 69. sekundou jedného
  behu je zhluk 24 „skokov", každý 0,13–0,20 m, všetky rovnaké, všetky pri `SessionTracking`
  bez hlásenej poruchy. To nie sú relokalizácie, to sú kroky.

  Príčina bola v tom, ako som počítal rýchlosť. ARCore dodáva pózy tempom kamery, teda výrazne
  pomalšie, než sa vykresľuje. Na snímku, keď nová póza dorazí, sa objaví pohyb za celý
  medzičas naraz — a delením jedným `Time.deltaTime` vyjde rýchlosť niekoľkonásobne vyššia,
  než aká naozaj bola. Teraz sa delí časom od poslednej **skutočnej zmeny pózy**.

  Skutočné relokalizácie boli v tom behu štyri, každá metrová: 1,46 · 3,36 · 1,80 · 1,70 m.
  Tie absolútny strop na dĺžku kroku zachytí ďalej.

- **Počítadlo sa spúšťalo skôr, než dorazila prvá póza.** Session hlási `SessionTracking`
  o snímok či dva skôr, než driver zapíše pózu, a dovtedy je kamera na počiatku sveta. V behu
  `230108` sa tak `Origin` zafixoval na (0,0,0), `From marker` meral od miesta, kde nikto
  nestál, a skok na prvú skutočnú pózu sa započítal ako relokalizácia. Teraz sa čaká, kým sa
  póza naozaj pohne.

- **Re-anchor bez značky tvrdil „sampling 0/30" donekonečna.** Keď sa za dve sekundy nenazbiera
  ani jedna vzorka, stav sa vráti na `none`.

- **Riadok v logu miešal dva snímky.** `SessionLogger` mohol bežať skôr než `CameraTravel`,
  takže zapísal aktuálnu pozíciu kamery spolu s odvodenými hodnotami z predošlého snímku.
  V behu `230108` to vidno na dvoch riadkoch s rovnakou pozíciou a inou `from_origin`. Poradie
  skriptov je teraz pevné: `CameraTravel` (−50) → `SessionLogger` (50) → `DiagnosticsHud` (60).

### Namerané v behu 225741

Po štarte je odometria čistá. Medzi značkami, teda počas súvislej chôdze:

| úsek | čas | prejdené | skoky |
|---|---:|---:|---:|
| mark-2 → mark-3 | 4,7 s | 0,76 m | 0 |
| mark-3 → mark-4 | 14,1 s | 8,06 m | 0 |
| mark-4 → mark-5 | 30,1 s | 13,62 m | 0 |
| mark-5 → mark-6 | 36,5 s | 21,07 m | 0 |

**43 metrov súvislej chôdze bez jediného skoku.** Zhluk falošných skokov aj skutočné
relokalizácie padli do prvých 85 sekúnd, keď sa telefónom manipulovalo.

## [0.1.3-alpha] — 2026-09-03

Vydané ako [v0.1.3-alpha](https://github.com/Robindhuil/FriLens/releases/tag/v0.1.3-alpha).

Prvý beh na **Redmi Note 10 Pro** s 0.1.2-alpha ukázal dve veci: oprava pózy funguje, a meranie
vzdialenosti má dve chyby, ktoré by v teréne skreslili výsledok.

### Fixed

- **Prejdená vzdialenosť zostávala nulová.** `CameraTravel` začínal počítať až po zosúladení
  a bez vytlačenej značky k zosúladeniu nikdy nedôjde. V logu z 55-minútového behu tak bolo
  `walked_m = 0.000`, hoci póza kamery sa preukázateľne hýbala v rozsahu 8 metrov. Počítadlo sa
  teraz spustí samo pri prvom snímku; zosúladenie ho naďalej vynuluje, takže číslo, ktoré test
  číta, je stále „od zosúladenia".

  Vedľajší efekt je dôležitejší než samotná oprava: **desaťmetrová kontrola sa dá spraviť bez
  značky**, teda ešte pred fázami 3a a 3b.

- **Relokalizácie ARCore sa počítali ako chôdza.** V tom istom behu boli tri skoky rýchlejšie
  než 3 m/s — najrýchlejší 2.85 m za 0.26 s, teda 10 m/s. Spolu **5.43 m zo 77 m, sedem percent
  dráhy**. Drift sa meria ako percento prejdenej vzdialenosti, takže sedem percent chyby ide
  priamo do osi merania. Kroky nad 4 m/s sa už do vzdialenosti nerátajú.

### Added

- **Počítadlo skokov.** Zahodené kroky sa nestrácajú — počítajú sa zvlášť a HUD ich ukáže vedľa
  priamej vzdialenosti (`6.2 m · 3 jumps 5.4 m`). Sú to momenty, keď ARCore opravil sám seba,
  a na obrazovke práve vtedy prekryv viditeľne skočí. Odlišuje to nález „prekryv sa vzďaľoval
  postupne" od „tracker sa prelokalizoval", čo sú dve rôzne príčiny.
- Stĺpce `jumps` a `jumped_m` v CSV, medzi `from_origin_m` a `since_align_s`.

### Opravené po review

Prehliadka logiky pred buildom našla štyri veci, z toho dve by pokazili meranie:

- **`CameraTravel` začínal počítať skôr, než naskočil tracking.** Kamera je dovtedy na
  počiatku sveta, takže `Origin` sa zafixoval na (0,0,0) a `From marker` by ukazoval
  vzdialenosť od nuly, nie od miesta, kde človek stál. Skok na prvú skutočnú pózu sa navyše
  započítal ako relokalizácia. Počítadlo teraz čaká na `SessionTracking`.
- **Zber vzoriek pre zosúladenie nemal časový limit.** Keď značka zmizla zo záberu uprostred
  série, rozobraté vzorky tam zostali a po návrate sa spriemerovali s novými — možno cez
  relokalizáciu, z inej vzdialenosti a uhla. Vyšlo by z toho zosúladenie, ktoré vyzerá
  odmerane a nie je. Po dvoch sekundách bez použiteľnej vzorky sa séria zahodí.
- **Filter skokov stál len na rýchlosti.** Dlhý snímok — zadrhnutie alebo prvý snímok po
  návrate z pozadia — spraví z dvojmetrového skoku zdanlivú prechádzku. Pribudol absolútny
  strop na dĺžku kroku.
- **`CameraTravel.Reset()` sa volalo ako Unity správa.** Editor volá `Reset()` sám pri
  pridaní komponentu alebo pri „Reset" v inšpektore. Premenované na `RestartFrom()`.

### Zmenené UI

HUD prekreslený podľa návrhu, ktorý preberá vizuálny jazyk z FriWorld-Hub: papier a inkoust,
tvrdé obrysy, tieň ako plná posunutá vrstva. Celé UI je po anglicky, rovnako ako CSV a logy.

- **Farby sú tokeny v USS a nikde inde.** C# nastavuje triedy, nikdy farby — aj bodka
  v tabletke režimu má triedy `pill-dot--ok` / `--idle` / `--accent`. Prefarbenie je jeden
  súbor, nie hľadanie po kóde.
- **`DiagnosticsHudView`** je jediná trieda, ktorá siaha na vizuálny strom. Nič nevytvára, len
  prepína triedy a texty na hierarchii, ktorá už existuje v UXML. `DiagnosticsHud` vie, čo
  čísla znamenajú; view vie, ako vyzerajú.
- **Preview prepína celý HUD jedným volaním** — banner do čierna so šrafou, číselník stlmený,
  hodnoty neutrálne, hlavné číslo na *not measuring*, Re-anchor vypnutý. Nedá sa skončiť
  napoly v Preview a vyzerať ako AR.
- Riadok `Device` a počítadlo skokov doplnené do návrhu, ktorý ich ešte nemal.
- Písma: Fredoka (nadpisy), Nunito (texty), JetBrains Mono (hodnoty). Mono má funkčný dôvod —
  hodnoty sa menia niekoľkokrát za sekundu a proporcionálne písmo by riadkami trhalo.
  Google dnes dáva Fredoka a Nunito len ako variabilné, takže rez 700 robí `-unity-font-style`.
- Deväť ikon z návrhu plus vygenerovaná ikona pre `Device`.

#### Štyri pasce UI Toolkitu, na ktoré sa narazilo

Všetky tiché — nič nevypíše chybu, len to vyzerá zle:

1. **UI Toolkit chce `UnityEngine.TextCore.Text.FontAsset`, nie `TMPro.TMP_FontAsset`.** TMP
   asset na tej istej ceste sa nenačíta a text sa jednoducho nevykreslí. Bez varovania, bez
   náhradného rezu.
2. **`var()` funguje pre farby, ale nie pre `-unity-font-definition`.** Font za premennou
   zmizne rovnako ticho. Cesty k fontom sú preto vypísané celé pri každom použití.
3. **`border-radius` kláti vodorovný a zvislý polomer zvlášť**, takže `999px` na širokom
   nízkom prvku spraví elipsu, nie pilulku. Polomery sú polovica výšky prvku.
4. **Prvky sa v riadku samy nezmenšujú.** Dlhá hodnota stlačila ikonu z 26 px na 3 px a jej
   glyf vyliezol von; hodnota `Alignment` zase pretiekla kartu o 30 px. Pevné rozmery
   dostali `flex-shrink: 0`, hodnota `flex-shrink: 1`.

## [0.1.2-alpha] — 2026-09-03

Vydané ako [v0.1.2-alpha](https://github.com/Robindhuil/FriLens/releases/tag/v0.1.2-alpha).
Obsahuje aj 0.1.1-alpha, ktorá sa samostatne nevydala.

### Testovacie zariadenia

| Telefón | ARCore | Poznámka |
|---|---|---|
| **Redmi Note 10 Pro** | ✅ trackuje | zariadenie, na ktorom sa bude testovať ďalej |
| **Redmi 11T** | ✅ trackuje | log z neho potvrdil chybu s `InputActionManager` |
| **Redmi 14C** | ❌ netrackuje | session sa spustí, kamera beží, tracking sa nikdy neustáli |

Diagnostika hardvéru. Po 0.1.1-alpha sa kamera konečne zapla — oprava so štartom AR rigu
zabrala — ale session naďalej neopustila `SessionInitializing` a póza kamery zostala presne
nulová. Táto verzia nič neopravuje; dáva appke schopnosť povedať prečo.

### Added

- **Riadok `Device` v HUD-e.** ARCore robí motion tracking cez VIO, čo bez gyroskopu nejde.
  Bez neho sa session otvorí, kamera nabehne a tracking sa nikdy neustáli — na obrazovke
  na nerozoznanie od session, ktorá je len pomalá. Ak `SystemInfo.supportsGyroscope` hlási
  nepravdu, HUD napíše **„no gyroscope — AR cannot track"** načerveno.
- **Časovač na zaseknutú session.** `SessionInitializing` nehlási žiadne zlyhanie —
  `notTrackingReason` zostáva `None`, lebo sa nič nepokazilo, tracking len nikdy
  nedokonverguje. Ako oranžové slovo to vyzeralo ako „ešte pracujem" donekonečna. Po 20
  sekundách HUD prepne na **„stuck initializing N s"** načerveno. Je to nález, nie stav.
- **Model telefónu a senzory do prvého riadku logu** — `device`, `android`, `gyro`, `accel`,
  `gfx`. Bez toho sa log, kde tracking nikdy nenaskočil, nedá odlíšiť od logu zo zariadenia,
  ktoré trackovať nikdy nevedelo.

### Changed

- **Appka už neverí `CheckAvailability()` naslepo.** Tá metóda odpovedá na otázku „dá sa tu
  použiť ARCore API", nie „vie toto zariadenie trackovať" — a na prvú stačí mať nainštalované
  Google Play Services for AR, čo ide aj na telefón bez potrebného hardvéru. Pribudli dve
  poistky:

  1. **Chýbajúci gyroskop sa kontroluje skôr než ARCore.** Motion tracking je vizuálno-
     inerciálny, takže bez gyroskopu niet z čoho počítať inerciálnu polovicu. Appka ide rovno
     do Preview a napíše prečo, namiesto toho, aby čakala na session, ktorá nikdy nenabehne.
  2. **Časový limit na `SessionInitializing`.** Zariadenie môže gyroskop mať a aj tak nikdy
     nedokonvergovať — necertifikovaný telefón bez kalibračného profilu robí presne to. Po 25
     sekundách appka AR vzdá a prepne do Preview s vysvetlením. Zostať v AR režime navždy
     znamená živý obraz z kamery a zamrznutý prekryv, čo vyzerá ako rozbitá appka namiesto
     nevhodného telefónu.

### Poznámka k 0.1.1-alpha

Oprava so štartom AR rigu bola v 0.1.1-alpha označená ako príčina toho, že session neopúšťala
`SessionInitializing`. **Nebola.** Build 0.1.0-alpha z releases — teda bez oboch opráv —
na inom telefóne trackuje správne, takže príčinou bol hardvér, nie poradie zapínania rigu.
Zmena v kóde zostáva, lebo vypínať `ARCameraManager` pod bežiacou session je aj tak zlé, ale
ako oprava tohto problému bola pripísaná neprávom.

### Oprava `InputActionManager` je potvrdená

Log z telefónu, ktorý ARCore zvláda, s buildom **0.1.0-alpha z releases** — teda bez oboch
opráv:

```
0.270   Ar, SessionInitializing, None
4.572   Ar, SessionTracking,     None      ← ARCore trackuje
…       55 sekúnd v SessionTracking
59.982  Ar, SessionInitializing, InsufficientLight
```

Po celý ten čas, vrátane 55 sekúnd v `SessionTracking`:

```
cam_x = cam_y = cam_z = 0.0000
cam_yaw = cam_pitch = cam_roll = 0.00
walked_m = 0.000
```

**ARCore trackoval bezchybne a póza sa aj tak do aplikácie nedostala.** Presne to je chyba,
ktorú `InputActionManager` opravuje: `TrackedPoseDriver` číta pózu cez `InputActionReference`
do `XRI Default Input Actions` a tie akcie bez neho nikto nezapne. Diagnóza sedela.

Zároveň sa ukázalo, že stĺpec `not_tracking_reason` funguje — pri zhoršenom svetle sa objaví
`InsufficientLight`. Na Redmi tam bolo `None` počas celej doby, čo teda naozaj znamenalo
„nič nezlyhalo", nie „appka to nevie prečítať". Dve rôzne poruchy, dva rôzne obrazy.

## [0.1.1-alpha] — 2026-09-03

Opravné vydanie. Prvý beh 0.1.0-alpha na telefóne ukázal, že AR strana nefungovala vôbec;
oboje spôsobili zmeny z fáz 2 a 5.

### Fixed

- **Kamera sa nikdy nehýbala.** V logoch z 0.1.0-alpha bola pozícia aj rotácia kamery presne
  `0.0000` po celý čas, vo všetkých piatich behoch. `TrackedPoseDriver` na `Main Camera` berie
  pózu cez `InputActionReference` do `XRI Default Input Actions`, a také akcie sa samy
  nezapnú — zapínal ich `InputActionManager`, ktorý bol vo fáze 2 odstránený ako zvyšok po
  tap-to-place. Bez neho by `walked_m` zostalo nulové aj po prejdení celej fakulty a celé
  meranie by nemeralo nič. Komponent je späť.

- **ARCore nikdy neopustil `SessionInitializing`.** `SessionModeController` vypínal celý AR
  rig hneď v `Start()`, teda aj `ARCameraManager`, kým bežala kontrola dostupnosti. `ARSession`
  je samostatný objekt a spustí session už v prvom snímku, takže ARCore naštartoval bez
  kamery a späť sa nechytil: čierne pozadie, žiadne snímky a `notTrackingReason` zostalo
  `None`, takže na obrazovke nebolo vidno dôvod. AR rig sa teraz nevypína vôbec; `PreviewRig`
  je v scéne vypnutý rovno a zapne ho až Preview vetva.

### Changed

- APK sa pomenúva `FriLens-<verzia>.apk` s pomlčkou namiesto medzery. GitHub premieňa medzeru
  v názve assetu na bodku, takže s pomlčkou sa adresa na stiahnutie dá odvodiť priamo
  z verzie a nemusí sa nikde opisovať.
- **Verziu stampuje build callback, nie len menu položka** (`VersionStamp.cs`). Držať verziu
  v kóde malo zabrániť tomu, aby sa Player Settings rozišli so skutočnosťou, ale samo to
  fungovalo len pre buildy spustené z menu FriLens. Build z Unity dialógu ten kód nikdy
  nespustil a potichu vydal predošlé číslo verzie — prvé APK 0.1.1-alpha vyšlo označené ako
  0.1.0-alpha, s opravami vnútri a zlým menom na obale. `IPreprocessBuildWithReport` sa
  spustí pri každom builde, nech ho začne kto chce.

### Overené na 0.1.0-alpha

Aj napriek tomu, že AR nefungovalo, prvý beh potvrdil:

- **Redmi 14C ARCore podporuje** — `CheckAvailability()` prešlo, appka išla do AR režimu.
  Predpoklad [ADR 004](docs/decisions/004-zariadenia-bez-arcore.md), že ho nepodporuje,
  neplatil. Rozhodnutie o `AR Optional` a Preview režime zostáva v platnosti pre iné
  zariadenia.
- HUD sa vykresľuje správne na výšku, nič nie je odrezané a **zmenšená kópia panelu, ktorá
  strašila v editorových snímkach, na telefóne nie je** — bol to artefakt `ScreenCapture`.
- Orientácia je zamknutá, appka pýta povolenie na kameru, CSV sa píše a všetky tlačidlá
  zapisujú udalosti (`mark-1`, `overlay-hidden`, `overlay-shown`, `realign-requested`).

## [0.1.0-alpha] — 2026-09-02

Prvý build. Nič z toho zatiaľ nebežalo na telefóne.

### Added

- Extraktor navigačných plôch z `navmesh.blend` — `FriLens > Extract Nav Meshes`, okno
  s výberom podlažia podľa prefixu, aj dávka cez všetkých deväť vnútorných podlaží.
  Vygenerované `ra0`–`ra3`, `rb0`–`rb3`, `rc0`.
- Zosúladenie prekryvu podľa vytlačenej značky. Póza sa priemeruje cez 30 snímok, nie
  odčíta z jedného — jeden snímok nesie šum trackera, nie chybu v zameraní značky.
- Diagnostický HUD v UI Toolkit: režim, stav trackingu, značka, čas od zosúladenia
  s rozptylom vzoriek, prejdená vzdialenosť, priama vzdialenosť od značky. Tlačidlá
  re-anchor, skrytie prekryvu a označenie meracieho bodu.
- Zápis behu do CSV v `Application.persistentDataPath`, 4 riadky za sekundu plus riadok
  pri každej udalosti.
- Preview režim pre telefóny bez ARCore — prekryv proti obyčajnému pozadiu s otočnou
  kamerou. Umožňuje overiť build, mesh, materiál, UI aj log na zariadení, ktoré AR nevie.
- `FriLens > Verify Alignment Math` — kontroly matematiky zosúladenia proti známym
  odpovediam, vrátane pasce so znamienkom kvaterniónu.
- Držanie obrazovky zapnutej po celú session. Zamknutie obrazovky ukončí AR session
  a zosúladenie po ňom už meria drift novej session.
- `FriLens > Build Android <verzia>` — stampne verziu, zbuilduje APK a uloží ho do
  `Documents/Robin/unity/frilens/<verzia>/` aj s `build-info.txt`.

### Overené na APK

Prvý build prešiel. `aapt dump badging` na `FriLens 0.1.0-alpha.apk` (43 MB):

| | |
|---|---|
| package | `sk.uniza.fri.frilens` |
| versionName / versionCode | `0.1.0-alpha` / `1` |
| minSdkVersion / targetSdk | 25 / 36 |
| native-code | `arm64-v8a` |
| orientácia | portrait |
| `com.google.ar.core` | **`optional`** — nainštaluje sa aj na zariadenie bez ARCore |
| `com.google.ar.core.InstallActivity` | prítomná, teda aj tok na doinštalovanie Play Services for AR |
| permissions | `CAMERA`, `INTERNET` |
| debuggable | nie, release build |

Vydané ako [v0.1.0-alpha](https://github.com/Robindhuil/FriLens/releases/tag/v0.1.0-alpha).
Repozitár bol pri tejto príležitosti zverejnený — release assety z privátneho repozitára sa
bez prihlásenia stiahnuť nedajú a tlačidlo na
[FriWorld-Hub](https://github.com/Robindhuil/FriWorld-Hub) by nefungovalo. Pred zverejnením
prekontrolované, že v repozitári nie je keystore, `.env` ani žiadny kľúč; `navmesh.blend` je
gitignorovaný, takže 300 MB sken sa nezverejnil.

### Changed

- ARCore prepnutý z `AR Required` na `AR Optional`. Pri `Required` sa appka na zariadení
  bez ARCore ani nenainštaluje, takže by sa na dostupnom telefóne neoverilo nič.
- ARCore `Depth` z `Required` na `Optional` — test nekreslí okluziu, požadovať depth API by
  len zúžilo zoznam telefónov.
- Min SDK z 30 na 25. Nižšie Unity 6000.4 nedovolí.
- Orientácia zamknutá na Portrait.
- Scéna presunutá a premenovaná na `Assets/_Game/Scenes/FriLensTest.unity`.

### Removed

- Šablónové UI, `Object Spawner`, `Screen Space Ray Interactor`, `Directional Light`,
  `ARPlaneManager`, `ARRaycastManager`, `InputActionManager`. `ARPlaneManager` išiel preč
  nielen kvôli CPU — kreslil prechodové štvorce po podlahe, teda po ploche, ktorej hranu má
  test čítať.
- Balíček `com.unity.xr.arkit` aj s osirenými assetmi. iOS sa nerobí.
- `XR Origin` odpojený od šablónového prefabu, čím počet závislostí scény na
  `MobileARTemplateAssets` a `Samples` klesol zo 16 na 1.

### Známe obmedzenia

- **Test v teréne sa v tejto verzii spraviť nedá.** Chýba vytlačená značka, jej zameraná
  póza a telefón s ARCore.
- `MarkerAnchor` stojí na počiatku, takže po zosúladení pristane prekryv na nezmyselnom
  mieste. Očakávané, nie chyba.
- Reference Image Library je prázdna, takže appka nemá čo sledovať. Obava, že prázdna
  knižnica zhodí build, sa **nepotvrdila** — build prešiel a v APK jednoducho nie je žiadna
  `.imgdb`.
- Na snímkach z editora sa vľavo hore objavuje zmenšená kópia UI panelu. Vyzerá to na
  artefakt `ScreenCapture`, potvrdiť sa to dá až na telefóne.
