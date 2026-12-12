# Predbežné výsledky: prvý mapovací prechod doma

**Verzia:** 0.4.0-alpha · **Dátum:** 2026-12-12 · **Zariadenie:** Xiaomi Redmi Note 10 Pro
(M2101K6G, `sweet`), Android 11, ARCore 1.56 · **Stav:** prvá skúška `build`; lokalizácia
(`localize`) ešte nebežala

Prvý prechod podľa [návrhu domáceho testu](2026-12-12-navrh-domaceho-testu-mapovania.md):
jedna miestnosť (obývačka), večer pri umelom svetle, asi 3,5 minúty mapovania.
Log `frilens-20261212-232843.csv`, prechod `frilens-20261212-232843-map1`.

## Telefón

Redmi Note 15 Pro (`25100RA69G`, `charoite`) ARCore nemá
([ADR 011](decisions/011-vymena-testovacieho-telefonu.md)). Prechod je preto z Redmi Note 10 Pro,
z ktorého sú aj všetky doterajšie merania. Na ňom ARCore beží, takže prijímanie nového telefónu
odpadá. MIUI bez SIM karty nepovolí „Inštalovať cez USB“; FriLens sa preto inštaluje z APK
nahraného do telefónu (`adb push`) a otvoreného v správcovi súborov.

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

## Čo opraviť

| čo | prečo | návrh |
|---|---|---|
| prvá snímka má pózu (0, 0, 0) a nulové otočenie | vznikla v snímke, keď sa po zmene rozlíšenia obnovilo sledovanie; `build` ju vyradil ako odľahlú | `MappingCapture` začne snímať až 0,5 s po obnovení sledovania |
| `camera_configuration` je `unknown` | `currentConfiguration` po nastavení ešte nevracia novú hodnotu | zapisovať rozlíšenie prvej snímky |
| monitor hlási „rozmazané“ takmer stále | prah 50 platí pre plné rozlíšenie, náhľad má 480 px | prah pre náhľad nastaviť podľa tohto behu (`--blur`) |

## Ďalej

1. `localize` na druhom prechode. Telefón bol medzitým vypnutý, takže druhý prechod bude v novej
   relácii a vyhodnotí sa po fite kurzu a posunu (ako „iný deň“).
2. Mapovanie cez deň: overí, či ostrosť a reprojekčná chyba vyjdú lepšie.
