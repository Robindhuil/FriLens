# ADR 012 — Poloha z obrazu namiesto značiek

**Verzia:** 0.3.2-alpha · **Dátum:** 2026-12-12 · **Stav:** prijaté (smer), otvorené (mierka,
referencia na dni otvorených dverí)

## Kontext

Zarovnanie zo značiek funguje: dve značky na západnej stene break roomu dávajú pri značke
2 – 3 cm a kurz s opakovateľnosťou okolo 0,1° ([ADR 010](010-kurz-z-poloh-znaciek-sklon-z-gravitacie.md),
[predbežné výsledky 0.3.1](../2026-10-03-predbezne-vysledky-0.3.1.md)). Jedna značka nestačí,
lebo kurz z jej natočenia má odchýlku 2,4°.

Platí to ale len pri značkách. Ďalej od nich ARCore driftuje: v doterajších behoch 0,41 – 0,48 m
a okolo 1° po 25 – 45 m chôdze. Po zakrytí kamery mapa skočí o 13 – 36 m. Aby značky držali
polohu všade, musela by byť značka všade: vytlačiť, nalepiť, zamerať a dať schváliť lepenie
na fakulte. A používateľ by na ne musel mieriť.

[Návrh lokalizácie bez značiek](../2026-10-02-navrh-lokalizacie-bez-znaciek.md) preto
navrhol určovať polohu z obrazu (VPS) voči mape, ktorá sa raz nafotí. Značky v ňom ostávali
pri mapovaní: mapa by sa zarovnala na model cez ne.

Najlepšia mapa by bol pôvodný laserový sken, z ktorého je model postavený
([ADR 001](001-zdroj-navmesh-geometrie.md), [ADR 003](003-poza-znacky-z-nav-polygonov.md)).
**Ten k dispozícii nie je.** Súbory `.rcp` od autora modelu sú len projekty ReCapu, dáta `.rcs`
k nim chýbajú a finálny `.max` na žiadne mračno bodov neodkazuje.

## Rozhodnutie

**1. Značky sa úplne nahradia určovaním polohy z obrazu.** Celý interiér fakulty slúži ako jedna
veľká značka. Používateľ značky nepotrebuje nikdy, ani pri mapovaní.

**2. Mapa sa robí kamerou telefónu**, nie laserovým skenerom. Mapovací režim vo FriLens ukladá
snímky (každých asi 30 cm alebo 10° otočenia) spolu s pózou z ARCore. Na notebooku z nich
hloc a COLMAP spočítajú mračno bodov: SuperPoint a LightGlue na grafickej karte, póza z ARCore
ako počiatočný odhad. Nový laserový sken sa robiť nebude. Mapa z telefónu nepotrebuje žiadny
ďalší prístroj a dá sa zopakovať, keď sa priestor zmení.

**3. Mapa sa vloží do modelu bez značiek.** Mračno sa výpočtom nasadí na steny modelu
(`navmesh.blend`, objekty `_wall_`). Jediný ručný krok je približná štartovacia poloha:
ťuknutie na pôdorys. Presnosť sa overí voči pevným bodom modelu (rohy, zárubne) a voči pásmu.

**4. Kód značiek ostáva ako porovnávací nástroj.** Je zmrazený od
[zmeny plánu 2026-10-03](../2026-09-05-plan-inzinierskeho-projektu.md#zmena-plánu-2026-10-03)
a slúži ako nezávislé pravítko, nie ako súčasť lokalizácie.

**5. Počíta notebook, telefón je naň pripojený káblom.** Lenovo Legion 5 s RTX 3060, Windows.
Spojenie je USB cez `adb reverse`, nie Wi-Fi: telefón sa popri tom nabíja a mapovanie nezávisí
od siete na fakulte. Priebeh sa sleduje naživo v **Rerun Vieweri**: 3D pohľad (telefón, trasa,
body ARCore, steny modelu), obraz z kamery, pôdorys s pokrytím podľa počtu smerov (červená,
žltá, zelená), varovania (rozmazanie, rýchle otáčanie, strata sledovania, skok) a časová os.
Obrazovku telefónu môže zrkadliť scrcpy. Prostredie pripraví
[`tools/mapping/setup.ps1`](../../tools/mapping/README.md).

**6. Najprv doma.** Telefón, notebook a kábel, žiadne značky. Zmapovať byt a druhým prechodom
overiť, či sa zábery v mape nájdu. Referencia je póza z ARCore v tom istom behu. Na fakultu sa
ide až s postupom, ktorý doma funguje.

## Dôsledky

**Mení sa semester 1.** Balíky 1.1 (zameranie štyroch značiek) a 1.2 (meranie zhody so značkou)
v pôvodnej podobe padajú. Nahrádza ich mapovanie a lokalizácia z obrazu, odhadom **31 – 44 h**:

| krok | h |
|---|---:|
| export pôdorysu a stien z modelu | 1 – 2 |
| monitor v Rerune (`tools/mapping/frilens_monitor.py`) | 8 – 10 |
| výpočet mapy (`tools/mapping/frilens_map.py`) | 6 – 8 |
| mapovací režim vo FriLens | 6 – 8 |
| test určovania polohy | 4 – 6 |
| nasadenie mapy na steny modelu | 6 – 10 |

Akceptačné kritériá semestra sa tým menia tiež. Výstupom semestra 1 sú doterajšie merania
a analýzy, návrh lokalizácie z obrazu a dôkaz realizovateľnosti z
[domáceho testu](../2026-12-12-navrh-domaceho-testu-mapovania.md).

**Hrozí kruhovosť.** Mapa nasadená na steny modelu meria polohu v súradniciach modelu. Keď sa
potom tou istou mapou meria, ako model sedí na budovu, meria sa model modelom
([ADR 007](007-vyuzitie-modelu-na-lokalizaciu.md)). Číslo zhody model↔budova preto musí mať
nezávislú referenciu: pásmo, alebo fit zo značiek ako porovnávací nástroj. Fit na steny ho
nenahrádza.

**Stanovište už nie je automaticky meracím bodom.** Plán počítal s tým, že herné stanovište je
zameraná značka, takže každý návštevník dáva meranie s referenciou. Bez značiek treba tú
referenciu na dni otvorených dverí vymyslieť inak.

**Opakujúce sa chodby sú hlavné riziko.** Rovnaké dvere a poschodia sa v mape zamieňajú. Proti
tomu pomáha štartovacia poloha z ťuknutia, hlasovanie cez viac snímok a barometer na podlažie
([návrh](../2026-10-02-navrh-lokalizacie-bez-znaciek.md#riziká-na-fri)).

## Otvorené

**Odkiaľ má mapa mierku.** ARCore podhodnocuje vzdialenosti o 2 – 3 %, takže mierka z jeho póz
je skreslená. Keby sa mierka fitovala na steny modelu, pohltila by chybu modelu, napríklad tých
6,7 cm na 9,86 m steny (−0,68 %). Je to ten istý problém, kvôli ktorému sa mierka nefituje
v ADR 010. Rozhodne sa, keď bude prvá mapa. Zvyšok fitu sa v každom prípade hlási ako číslo.

**Referencia na dni otvorených dverí.** Viď dôsledky.

## Nezvolené

**Značky len pri mapovaní** (variant z návrhu 2026-10-02). Každý zmapovaný priestor by
potreboval zameranú značku a každé premapovanie človeka so značkami. Rozšírenie mapy na ďalšie
podlažie by znamenalo ďalšie značky.

**Hotové VPS (Immersal, Niantic Lightship).** Merali by cudzí systém, nie tento. Ako
porovnávacia referencia môžu byť užitočné.

**Wi-Fi medzi telefónom a notebookom.** Závisí od siete, ktorú na fakulte neovládame, a telefón
by sa počas mapovania vybíjal.

## Súvisiace

- [Návrh lokalizácie bez značiek](../2026-10-02-navrh-lokalizacie-bez-znaciek.md): ako VPS
  funguje, riziká, pôvodný variant so značkami.
- [ADR 007 — Využitie znalosti modelu na lokalizáciu](007-vyuzitie-modelu-na-lokalizaciu.md):
  kruhovosť a samostatne merané režimy.
- [ADR 010 — Kurz z polôh značiek](010-kurz-z-poloh-znaciek-sklon-z-gravitacie.md): prečo sa
  mierka nefituje.
- [ADR 011 — Výmena testovacieho telefónu](011-vymena-testovacieho-telefonu.md).
- [`tools/mapping`](../../tools/mapping/README.md): príprava notebooku.
