# Predbežné výsledky: prvý mapovací prechod doma

**Verzia:** 0.4.0-alpha · **Dátum:** 2026-12-12 a 13 · **Zariadenie:** Xiaomi Redmi Note 10 Pro
(M2101K6G, `sweet`), Android 11, ARCore 1.56 · **Stav:** `build` prešiel; `localize` prešiel
v úspešnosti a polohe, v uhle nie (príčina nájdená, viď [lokalizácia](#localize-druhý-prechod-v-novej-relácii))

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

## Čo opraviť

| čo | prečo | návrh |
|---|---|---|
| **póza a obraz z rôznych okamihov** (~40 ms) | chyba uhla 2,5° pri lokalizácii, rastie s otáčaním | brať pózu kamery pre snímku podľa časovej značky obrazu (`XRCpuImage.timestamp`, póza z `frameReceived` toho istého snímku) |
| hranica 60 °/s je voľná | väčšina snímok pri 30 – 60 °/s, ostrosť nízka | znížiť na 30 °/s |
| prvá snímka má pózu (0, 0, 0) a nulové otočenie | vznikla v snímke, keď sa po zmene rozlíšenia obnovilo sledovanie; `build` ju vyradil ako odľahlú | `MappingCapture` začne snímať až 0,5 s po obnovení sledovania |
| `camera_configuration` je `unknown` | `currentConfiguration` po nastavení ešte nevracia novú hodnotu | zapisovať rozlíšenie prvej snímky |
| monitor hlási „rozmazané“ takmer stále | prah 50 platí pre plné rozlíšenie, náhľad má 480 px | prah pre náhľad nastaviť podľa tohto behu (`--blur`) |

## Ďalej

1. Opraviť časovanie pózy a obrazu v `MappingCapture` (aj nulovú prvú snímku a hranicu 30 °/s),
   nový build appky.
2. Zopakovať oba prechody: mapu a druhý prechod **v tej istej relácii** (bez reštartu appky),
   aby sa dalo porovnať priamo s ARCore, a v ňom zakryť kameru na 15 s počas zapnutého `map`.
3. Mapovanie cez deň: overí, či ostrosť a reprojekčná chyba vyjdú lepšie.
