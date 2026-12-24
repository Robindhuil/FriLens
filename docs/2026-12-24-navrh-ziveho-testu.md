# Návrh: živý test polohy z obrazu, najprv doma

**Verzia:** 0.5.0-alpha · **Dátum:** 2026-12-24 · **Stav:** návrh schválený, notebook aj appka
hotové a overené bez telefónu (kroky 1 až 3), čaká sa na build a test doma

Že sa telefón v mape nájde, je zmerané
([break room](findings/2026-12-22-break-room-zamena-dveri-a-priory.md),
[chodby](findings/2026-12-24-chodby-naklon-mapy-a-dva-smery.md)), vždy však dodatočne z uložených
snímok. **Cieľ:** telefón pošle snímku, notebook vráti polohu a appka podľa nej položí prekryv na
skutočné miesto, počas chôdze. Skúša sa doma na mape bytu z 13. decembra, takže test zároveň ukáže,
ako mapa znesie iný deň. Pre semester 1 je to živá časť dôkazu realizovateľnosti
([ADR 012](decisions/012-poloha-z-obrazu-namiesto-znaciek.md)).

## Rozhodnutia

| otázka | rozhodnutie |
|---|---|
| kde sa poloha počíta | na notebooku, telefón je na kábli (`adb reverse`, port 47800 ako doteraz) |
| odkiaľ sú snímky | z mapovacieho režimu `map`, tie isté, ktoré sa ukladajú na telefón |
| kedy sa pýta | po každej uloženej snímke (30 cm alebo 10°), naraz najviac jedna otázka |
| čo notebook vráti | kam patrí počiatok mapy v súradniciach ARCore: posun a kurz |
| čo appka ukáže | body mapy bytu, tie majú sadnúť na skutočné hrany |
| ako sa potlačia zlé odpovede | medián posledných troch odpovedí |
| ktorá mapa | `frilens-20261213-175826-map1-hloc` (telefón, 97 % snímok, 2,9 cm voči ARCore) |

Prekryv fakulty sa doma nepoužije, nemá tam na čo sadnúť. Nasadenie mapy na model budovy je
samostatný krok podľa ADR 012 a tento test naň nečaká.

## Overené na notebooku (2026-12-24)

**Čas jednej polohy**, siete nahraté v pamäti, 37 snímok ranného prechodu v mape z večera:

| kandidátov z mapy | medián | 90. percentil | nájdených | medián chyby |
|---|---|---|---|---|
| **10** | **0,89 s** | 0,97 s | 86 % | 4,7 cm |
| 5 | 0,53 s | 0,59 s | 78 % | 4,8 cm |
| 3 | 0,39 s | 0,41 s | 76 % | 4,8 cm |

Zostáva 10 kandidátov: ušetrených 0,4 s nestojí za desatinu stratených snímok, lebo medzi
odpoveďami drží polohu ARCore. Asi štyri pätiny času berie párovanie (LightGlue). Nahratie sietí a mapy
trvá 16 s, grafická karta potrebuje 1,3 GB zo 6. Snímka má asi 310 kB, čo je na USB zanedbateľné.

**Stačí jedna odpoveď na umiestnenie prekryvu?** Prepočítané z hotových lokalizácií: každá snímka
umiestni prekryv sama a porovná sa s fitom celého prechodu, 3 m pred kamerou.

| prechody | jedna odpoveď, medián / 95. percentil | medián z troch | chyba nad 50 cm, jedna / z troch |
|---|---|---|---|
| byt, iná relácia (2) | 6 / 17–23 cm | 6 / 15–20 cm | 0 % / 0 % |
| break room, iná relácia (6) | 7–11 / 15–25 cm | 6–11 / 14–24 cm | 0,6–1,1 % / 0–0,9 % |

Prekryv sa teda môže ukázať hneď po prvej odpovedi. Medián z troch odreže väčšinu ojedinelých
omylov, zložitejší filter pre tento test netreba. Referencia je ARCore, nie skutočnosť.

## Ako to pôjde

```
telefón                                          notebook (frilens_monitor.py live --locate <mapa>)
 pripojenie                       ◄── cloud ──── body mapy, raz po pripojení
 map: snímka + póza ARCore ─────────  ask ────►  SuperPoint, NetVLAD, LightGlue, PnP (0,9 s)
 posun mapy, kotva ARCore         ◄── place ──── póza kamery v mape → kam patrí mapa v ARCore
```

**Prečo sa vracia posun mapy a nie poloha telefónu.** Kým notebook počíta, telefón ide ďalej.
Notebook pozná pózu ARCore z okamihu snímky, takže vie povedať, kde v súradniciach ARCore mapa
leží. To platí aj o sekundu neskôr a oneskorenie prekryv neposunie. Zvislicu majú mapa aj ARCore
spoločnú z gravitácie, preto stačí posun a kurz, ako v `localize`.

### Správy

Rozšírenie [`protocol.py`](../tools/mapping/protocol.py), formát ostáva (riadok JSON, za ním dáta):

```
telefón → notebook
{"t":"ask","id":17,"time":12.3,"p":[…],"q":[…],"k":[fx,fy,cx,cy],"gen":2,"cam":{…},"n":…}   + JPEG
notebook → telefón
{"t":"cloud","n":…}                                             + float32 x, y, z, asi 4000 bodov
{"t":"place","id":17,"gen":2,"time":12.3,"ok":true,"p":[…],"q":[…],"inl":412,"ms":905}
{"t":"place","id":17,"gen":2,"time":12.3,"ok":false,"inl":21,"ms":880}      snímka sa v mape nenašla
```

`gen` je `CameraTravel.JumpGeneration`, teda poradové číslo mapy ARCore. Keď ARCore medzi otázkou
a odpoveďou skočí, odpoveď platí pre staré súradnice: appka ju zahodí a notebook začne medián odznova.

`cam` sú tri polia z `capture.json` (telefón, orientácia obrazovky, otočenie obrazu). Určujú, ako je
snímka otočená voči kamere. Bez nich by mapa z GoPro alebo telefón naležato dali zlý kurz.

Režim zapína správa `cloud`. Keď monitor beží bez `--locate`, nepošle ju a appka sa správa ako dnes.

### Zmeny

| súbor | zmena |
|---|---|
| `tools/mapping/frilens_live.py` (nový) | `Locator`: siete a mapa v pamäti, z otázky spraví odpoveď; `check` prehrá nahraný prechod bez telefónu |
| `tools/mapping/frilens_monitor.py` | `live --locate <…-hloc>`: otázky počíta vlastné vlákno, vždy len najnovšiu; body mapy aj v Rerune; záznam odpovedí `<prechod>-live.csv` |
| `tools/mapping/protocol.py` | tri nové správy |
| `MonitorLink.cs` | číta aj odpovede (dnes len posiela), posiela `ask` |
| `MappingCapture.cs` | po uložení snímky ju dá aj spojeniu, ak práve nečaká na odpoveď |
| `LiveMap.cs` (nový) | body mapy ako malé štvorsteny (1,5 cm) pod vlastným `AnchoredRoot`; umiestni ich podľa `place` |
| `SceneWiring.cs`, `DiagnosticsHud` | zapojenie; riadok *Poloha*: `412 bodov · 1.1 s`, `nenájdená 3×` alebo `bez notebooku`; prekryv budovy sa skryje; `Mark` zapíše aj polohu telefónu v mape |

Snímky bytu idú len cez kábel do notebooku. Ďalej sa ukladajú aj na telefón, každý živý beh sa teda
dá prepočítať aj cez `localize` a porovnať s tým, čo appka ukázala.

## Test doma

Bežať má najviac 3 minúty naraz: appka pri mapovaní po asi 3,5 minúte klesne na 3–7 snímok za
sekundu. Unity na notebooku treba zavrieť, vedľa neho už raz došla pamäť (`WinError 1455`).

1. **Štart.** Zapnúť appku na ľubovoľnom mieste bytu, `map`, rozhliadnuť sa.
2. **Návrat na miesto.** Tri miesta označené páskou, každé tak, aby sa oň dal telefón oprieť vždy
   rovnako. Prejsť ich dookola trikrát a pri každom stlačiť `Mark`. Appka k značke zapíše polohu
   telefónu v mape. Páska je referencia nezávislá od ARCore.
3. **Zakrytie.** Zakryť kameru, prejsť 2 až 3 m, odkryť. Dnes po tomto ARCore skočí o metre
   alebo ostane posunutý bez skoku ([ADR 006](decisions/006-kotvenie-a-strata-trackingu.md)).
4. **Mimo mapy.** Ísť tam, kde mapa nie je, alebo mieriť na holú stenu. Prekryv nesmie odskočiť.
5. **Obraz.** Snímka obrazovky z troch miest, či body sedia na hranách nábytku a dverí.

| čo | v poriadku, ak |
|---|---|
| prvá poloha od zapnutia `map` | do 10 s |
| od snímky po umiestnenie prekryvu | medián do 2 s |
| nájdených snímok | aspoň 70 % (z 13. decembra vychádza 86 %) |
| návrat na to isté miesto | medzi návratmi do 15 cm a 2° |
| po odkrytí kamery | prekryv na mieste do 10 s |
| pri pohľade mimo mapy | žiadny skok prekryvu nad 50 cm |

Keď podiel nájdených snímok vyjde nízky a beh z 13. decembra je cez ten istý program v poriadku,
príčinou je najskôr zmenený byt alebo svetlo. To je tiež výsledok a hovorí, ako rýchlo mapa starne.

## Poradie

1. `frilens_live.py` a `check` na prechode z 13. decembra. Musí dať to isté čo `localize`:
   podiel nájdených do 5 percentuálnych bodov, medián do 1 cm. Bez telefónu a bez buildu.
2. Monitor s `--locate`. Namiesto telefónu nahraný prechod cez skutočný port, tým sa overia správy
   a oneskorenie notebooku.
3. Appka a overenie výpočtu posunu v editore, ako majú ostatné časti (`…Verifier`).
4. Build spustí Robin, potom test doma.

Keby neprešiel krok 1 alebo 2, na build sa nečaká zbytočne.

### Výsledok krokov 1 a 2 (2026-12-24)

Ranný prechod z 13. decembra v mape z toho večera, bez telefónu:

| | priamo, celý prechod | cez port monitora, 60 s v reálnom čase | `localize` |
|---|---|---|---|
| nájdených | 281/327 (86 %) | 36/41 (88 %) | 281/327 (86 %) |
| medián zvyšku po fite | 5,2 cm, 0,92° | | 5,1 cm, 0,92° |
| prekryv 3 m pred kamerou, medián / 95. percentil | 5,5 / 14,7 cm | 7,5 / 26,0 cm | |
| čas odpovede, medián / 90. percentil | 0,92 / 1,04 s | 1,00 / 1,19 s | |

Pri chôdzi pribúdajú snímky rýchlejšie než odpovede: zo 99 snímok sa falošný telefón opýtal na 41,
teda raz za asi 1,5 s. Prenos USB káblom a rýchlosť appky v tom nie sú. Mapa aj prechod sú z toho
istého dňa.

S `localize` sa program zhodne aj v mapách z fakulty z GoPro, skúšané na prvých 20 s prechodu: break
room 19/19 snímok, chodba B v dvoch kusoch 22/25.

### Výsledok kroku 3 (2026-12-24)

Kód appky bežal v editore proti skutočnému monitoru s `--locate`: 12 snímok ranného prechodu zo štyroch
miest, 11 nájdených, odpoveď za 0,95 až 1,2 s (prvá po spustení 3,3 s). Nájdená mapa sa vykreslila
z pózy telefónu a položila na fotku. Na troch kontrolovaných snímkach body sedia na skrinke, gauči aj
kvetoch. Pri nenájdenej snímke mapa ostala, kde bola.

V editore sa nedá overiť kotva ARCore, rýchlosť appky na telefóne, čitateľnosť bodov cez kameru ani
zahodenie odpovede po skutočnom skoku ARCore.

## Riziká

| riziko | čo s ním |
|---|---|
| appka pri `map` spomalí | behy do 3 minút; ak by to prekážalo, samostatné snímanie bez zápisu na disk |
| stlačenie `map` zhodí sledovanie na 1,5 s | prvá odpoveď príde až po ňom, prekryv sa tým nepokazí |
| body mapy na obrazovke nečitateľné | menej bodov a väčšie, zoradené podľa počtu snímok, ktoré ich vidia |
| kotva ďaleko od telefónu | v byte do 10 m nevadí; na fakulte treba kotviť blízko používateľa, inak sa malá chyba kurzu zväčší |

## Čo sem nepatrí

- **Odmietanie nereálnych skokov a poloha mimo chodiacej plochy.** Stavia na tomto teste, má vlastnú
  kartu na boarde.
- **Mapa fakulty v appke.** Rovnaký postup pôjde s mapou break roomu, najprv však doma.
- **Nasadenie mapy na model budovy** a prekryv stien.
- **Výpočet v telefóne** bez notebooku.

## Nezvolené

**Vlastné snímanie len pre živú polohu.** Telefón by nezapisoval na disk a menej by sa spomaľoval.
Znamenalo by to druhú kópiu snímania aj s opravou pózy o jeden snímok, a beh by sa nedal prepočítať.

**Samostatný program vedľa monitora.** Telefón má jedno spojenie a monitor ho už drží, aj s
`adb reverse` a opätovným pripájaním.

**Menej kandidátov.** Rýchlejšie o 0,4 až 0,5 s, no stratí sa 8 až 10 percentuálnych bodov nájdených snímok.
