# Predbežné výsledky: prvý mapovací prechod doma

**Verzia:** 0.4.0-alpha a 0.4.1-alpha · **Dátum:** 2026-12-12 a 13 · **Zariadenie:** Xiaomi Redmi
Note 10 Pro (M2101K6G, `sweet`), Android 11, ARCore 1.56 · **Stav:** nočný beh (0.4.0) mal chybu
uhla z časového posunu pózy; ranný beh (0.4.1, opravené časovanie) prešiel všetkými kritériami
pred zakrytím kamery, viď [ranný beh](#ranný-beh-0-4-1-alpha-13-12-cez-deň)

Prvý prechod podľa [návrhu domáceho testu](2026-12-12-navrh-domaceho-testu-mapovania.md):
jedna miestnosť (obývačka), večer pri umelom svetle, asi 3,5 minúty mapovania.
Log `frilens-20261212-232843.csv`, prechod `frilens-20261212-232843-map1`.

## Telefón

Redmi Note 15 Pro (`25100RA69G`, `charoite`) ARCore nemá
([ADR 011](decisions/011-vymena-testovacieho-telefonu.md)). Prechod je preto z Redmi Note 10 Pro,
z ktorého sú aj všetky doterajšie merania. Na ňom ARCore beží, takže prijímanie nového telefónu
odpadá. MIUI bez SIM karty nepovolí „Inštalovať cez USB“; FriLens sa preto inštaluje z APK
nahraného do telefónu (`adb push`) a otvoreného v správcovi súborov.

### Podmienky: výsledky sú pesimistické pre hardvér a svetlo

- **Šošovka hlavnej kamery je poškodená**: na obraze sú šmuhy, ktoré sa nedajú utrieť. Znižujú
  kontrast, rozptyľujú svetlo a sú na tom istom mieste každého záberu.
- Redmi Note 10 Pro je **lacný, starší telefón** so slabším senzorom (viac šumu pri slabom svetle).
- Oba prechody boli **v noci pri umelom svetle**: medián ostrosti snímok 31, na konci
  `InsufficientLight`.

Všetko z toho zhoršuje lokalizáciu aj samotné sledovanie ARCore, teda aj **referenciu**, s ktorou
sa lokalizácia porovnáva. Lepší telefón a denné svetlo by mali výsledky zlepšiť, nie zhoršiť.
Pre prostredie to ale spodná hranica nie je: obývačka je malá a plná textúry, chodby fakulty
sú dlhé, holé a opakujúce sa.

Vplyv sa oddelí po jednom faktore: ten istý telefón cez deň (svetlo), potom lepší telefón
v tej istej obývačke (kamera), až potom fakulta. Čísla z rôznych telefónov sa nemiešajú
([ADR 011](decisions/011-vymena-testovacieho-telefonu.md)).

## `build`: všetky kritériá prešli

| čo | hodnota | hranica | |
|---|---|---|---|
| snímok v mape | 350/367 (95 %) | ≥ 90 % | áno |
| kusov mapy | 1 | 1 | áno |
| reprojekčná chyba | 1,46 px | < 1,5 px | áno |
| čas výpočtu | 19,9 min | ≤ 30 min | áno |
| otočenie obrazu voči kamere | 89,6° (mimo osi 1,7°) | násobok 90° ± 5° | áno |

- 37 610 bodov 3D mapy, 4,9 pozorovania na bod.
- Odchýlka SfM od ARCore po nasadení: medián **8,5 cm**, 90. percentil 15,9 cm, maximum
  74,3 cm. V tom je aj drift ARCore počas prechodu.
- Snímky 1920×1080, intrinziky z ARCore fx 1384, cx 966, cy 538. Nevypadla ani jedna (367 z 367).
- Nezaradených 17 snímok leží hlavne na jednom úseku pri stene (pôdorys `plan.png` vo výstupe).

Otočenie 89,6° s odchýlkou od osi 1,7° znamená, že **`m_Transformation = MirrorX` je správne**:
obraz nie je zrkadlový, len otočený, lebo senzor je na šírku a telefón na výšku.

Reprojekčná chyba 1,46 px je tesne pod hranicou. Pravdepodobná príčina je svetlo: medián
ostrosti snímok (rozptyl laplaciánu na plnom rozlíšení) je len 31 a 283 z 367 snímok je pod 50.
Na konci prechodu hlásil ARCore `InsufficientLight`.

## `localize`: druhý prechod v novej relácii

Druhý prechod tou istou obývačkou (`frilens-20261213-002635-map1`, 469 snímok, 3,3 min, inou
trasou) bol v novej relácii ARCore, lebo telefón bol medzitým vypnutý. Vyhodnotil sa preto ako
„iný deň“: ARCore nového prechodu sa natočí a posunie na mapu (4 stupne voľnosti) a meria sa,
čo ostane.

| čo | hodnota | hranica | |
|---|---|---|---|
| lokalizovaných (≥ 50 inlierov) | 366/469 (78 %) | ≥ 70 % | áno |
| medián zvyšku po fite | **5,1 cm**, **2,52°** | ≤ 15 cm a 1,5° | poloha áno, uhol **nie** |
| po strate sledovania v 27. s | lokalizovaná | do 3. snímky | áno, viď pozn. |

Inlierov na lokalizovanú snímku: medián 287, 90. percentil 879. Uhol: 10. percentil 0,92°,
90. percentil 6,84°.

**Chyba uhla rastie s rýchlosťou otáčania**, poloha takmer nie:

| otáčanie telefónu | snímok | chyba uhla (medián) | chyba polohy (medián) |
|---|---|---|---|
| 5 – 15 °/s | 29 | 1,26° | 3,9 cm |
| 15 – 30 °/s | 112 | 2,15° | 4,5 cm |
| 30 – 60 °/s | 223 | 2,80° | 5,5 cm |

To ukazuje na **časový posun medzi obrazom a pózou** v `MappingCapture`: póza sa berie
v `LateUpdate` toho istého okamihu, ale `TryAcquireLatestCpuImage` vráti obraz o niečo starší.
Zhruba 1° + 0,04 s × uhlová rýchlosť, teda posun okolo 40 ms. Spec toto riziko uvádzal
(„Póza a obraz musia pochádzať z toho istého snímku ARCore“). Pri pomalom otáčaní (5 – 15 °/s)
by kritérium prešlo. Chyba je v referencii (póza z ARCore), nie v lokalizácii, ale v teste ich
nevieme oddeliť, kým sa časovanie neopraví.

Väčšina snímok vznikla pri 30 – 60 °/s; hranica 60 °/s je pre mapovanie zrejme príliš voľná aj
kvôli rozmazaniu.

**Pozn.:** „po strate sledovania v 27. s“ je prerušenie pri zapnutí `map` (zmena rozlíšenia
kamery), nie zakrytie dlaňou. Zakrytie dlaňou prišlo až po vypnutí `map` (233 s), takže tento
prechod skutočný test so zakrytím neobsahuje.

## Ranný beh (0.4.1-alpha, 13. 12. cez deň)

Opravené časovanie pózy, hranica 30 °/s, nové GUI monitora. Oba prechody v jednej relácii
(log `frilens-20261213-104255`), v druhom dvakrát zakrytá kamera (421–442 s a 466–481 s).
Telefón na kábli, monitor naživo.

**Súhrny monitora** (`prechody.csv`):

| | prechod 1 (mapa) | prechod 2 (test) |
|---|---|---|
| snímky | 327 | 308 (1 zlyhaná) |
| trvanie | 193 s | 220 s |
| pokrytie zelené / žlté / červené | 28 / 47 / 25 % | 39 / 29 / 33 % |
| straty sledovania, naslepo | 0 | 4, 37 s |
| skoky ARCore | 2 | 6, najväčší 4,65 m po zakrytí |
| batéria, teplota max | 100 %, 39,5 °C | 97 %, 42,4 °C |
| fps (medián) | 25 | 25 |

**`build`: všetko prešlo, lepšie ako v noci**

| | noc (0.4.0) | ráno (0.4.1) |
|---|---|---|
| snímok v mape | 350/367 (95 %) | 325/327 (99 %) |
| reprojekčná chyba | 1,46 px | 1,44 px |
| otočenie obrazu, mimo osi | 89,6°, 1,7° | 89,8°, **0,7°** |
| odchýlka SfM od ARCore (medián, 90. perc.) | 8,5 cm, 15,9 cm | **4,7 cm, 9,4 cm** |
| čas výpočtu | 19,9 min | 16,6 min |

**`localize` druhého prechodu v tej istej relácii**, po úsekoch oddelených zakrytím kamery:

| úsek | snímky | lokalizovaných | chyba medián | 90. percentil |
|---|---|---|---|---|
| pred zakrytím (319–421 s) | 180 | 164 (91 %) | **5,4 cm, 0,87°** | 10,7 cm, 1,88° |
| po 1. zakrytí, 21 s (421–466 s) | 32 | 31 (97 %) | 4,4 cm, 0,61° | 7,8 cm, 1,18° |
| po 2. zakrytí, 16 s (466–536 s) | 96 | 92 (96 %) | 334 cm, 162° | 468 cm, 163° |

- **Pred zakrytím prešli všetky kritériá** tej istej relácie (≥ 90 %, medián ≤ 10 cm a 1°,
  90. percentil ≤ 25 cm a 3°).
- **Časový posun pózy je opravený:** odhad v správe +10 ms (v noci +40 ms), uhol 1,20° namiesto
  1,24°, teda už bez merateľného vplyvu.
- **Po prvom zakrytí sa ARCore vrátil do správnych súradníc**, lokalizácia aj ARCore sedia.
- **Po druhom zakrytí sa ARCore stratil:** oproti mape bol otočený o 162° a posunutý o 4,6 m
  a v 500. s uskočil ešte raz o 3,7 m. Lokalizácia z obrazu pritom našla 96 % snímok a obe
  kontroly „po zakrytí“ prešli (lokalizovaná do 3. snímky po odkrytí). Veľká chyba v tomto
  úseku je chyba ARCore, nie mapy: presne prípad, ktorý má poloha z obrazu opraviť.
- Celková správa preto hlási medián 7,3 cm a 1,24° a 90. percentil 411 cm: tie čísla miešajú
  úsek, kde je ARCore stratený, a nedajú sa čítať ako chyba lokalizácie.

**Ranný prechod v nočnej mape** (iný deň a iné svetlo; prvý ranný prechod hľadaný v mape
z `frilens-20261212-232843-map1`, vyhodnotené po fite kurzu a posunu):

| | výsledok | hranica | |
|---|---|---|---|
| lokalizovaných | 282/327 (86 %) | ≥ 70 % | áno |
| medián zvyšku | 5,1 cm, 1,77° | ≤ 15 cm a 1,5° | poloha áno, uhol nie |
| to isté s otočením obrazu z rannej mapy | 5,1 cm, **0,93°** | | áno |

Uhol neprešiel pre korekciu otočenia obrazu voči kamere, ktorú `build` uložil do nočnej mapy:
spočítala sa ešte s pózami posunutými o snímok (mimo osi 1,7° oproti 0,7° ráno). S korekciou
z rannej mapy, spočítanou s opraveným časovaním, je uhol 0,93° a 90. percentil 2,38°. Táto
korekcia je vlastnosť telefónu, nie mapy, takže ju treba určiť raz na zariadenie z dobrého
prechodu a nebrať z mapy. **Mapa z noci telefón cez deň našla v 86 % snímok s chybou 5 cm.**

Od 13. 12. to `localize` robí sám: korekciu berie z najlepšej mapy toho istého telefónu.
Opakovaný beh dal 282/327, 5,1 cm a **0,93°** (prešiel) a odhad časového posunu klesol na
+0 ms, takže 1,77° bola celé chyba korekcie, nie časovania.

## Čo opraviť

| čo | prečo | návrh |
|---|---|---|
| **póza a obraz z rôznych okamihov** (~40 ms) | chyba uhla 2,5° pri lokalizácii, rastie s otáčaním | brať pózu kamery pre snímku podľa časovej značky obrazu (`XRCpuImage.timestamp`, póza z `frameReceived` toho istého snímku) |
| hranica 60 °/s je voľná | väčšina snímok pri 30 – 60 °/s, ostrosť nízka | znížiť na 30 °/s |
| prvá snímka má pózu (0, 0, 0) a nulové otočenie | vznikla v snímke, keď sa po zmene rozlíšenia obnovilo sledovanie; `build` ju vyradil ako odľahlú | `MappingCapture` začne snímať až 0,5 s po obnovení sledovania |
| `camera_configuration` je `unknown` | `currentConfiguration` po nastavení ešte nevracia novú hodnotu | zapisovať rozlíšenie prvej snímky |
| monitor hlási „rozmazané“ takmer stále | prah 50 platí pre plné rozlíšenie, náhľad má 480 px | prah pre náhľad nastaviť podľa tohto behu (`--blur`) |

## Ďalej

1. Otočenie obrazu voči kamere ako konštanta telefónu (karta na boarde).
2. Fakulta: break room a priľahlá chodba, porovnanie so zarovnaním zo značiek a pásmom.
3. Lepší telefón v tej istej obývačke, aby sa oddelil vplyv poškodenej šošovky.
