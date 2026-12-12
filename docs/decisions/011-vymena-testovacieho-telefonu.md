# ADR 011 — Výmena testovacieho telefónu

**Verzia:** 0.4.0-alpha · **Dátum:** 2026-12-12 · **Stav:** prijaté; telefón vybraný,
overenie dvoma testami nižšie ešte čaká

> **Doplnené 2026-12-12:** Xiaomi 11T Pro ARCore nemá (overené na telefóne).
> Prvá možnosť nižšie tým odpadá; ďalej sa ide podľa záloh. Domáci test sa robí až na telefóne
> s ARCore ([návrh testu](../2026-12-12-navrh-domaceho-testu-mapovania.md)).
>
> **Vybrané 2026-12-12: Xiaomi Redmi Note 15 Pro, 256 GB.** Je na Googlovom zozname
> podporovaných zariadení ARCore, takže na rozdiel od 11T Pro nejde o necertifikovaný telefón.
> Ostáva ho prijať tými istými dvoma testami ako ktorýkoľvek iný (8 m úsek proti pásmu,
> zarovnanie z dvoch značiek). Pri prvom spustení zapísať presné označenie modelu z logu
> (`device …` v prvom riadku), lebo zoznam ARCore uvádza konkrétne varianty.
>
> **Overené 2026-12-12: tento variant ARCore nemá.** Telefón je `25100RA69G`, kódové meno
> `charoite` (EÚ, `charoite_eea`), Android 15. Obchod Play hlási „Táto aplikácia je k dispozícii
> iba pre vaše ostatné zariadenia“. Oficiálne APK Google Play Services for AR 1.58 z GitHubu
> (podpísané Google Inc.) sa nainštaluje, ale v logu píše „Could not locate device profile for
> Redmi/charoite_eea/charoite“ a relácia sa nevytvorí; vynútené stiahnutie profilov vrátilo
> `NO_PROFILE_UPDATE`. FriLens 0.4.0-alpha preto prejde do Preview. Riadok „REDMI Note 15 Pro“
> na zozname teda zrejme patrí inému variantu s iným kódovým menom.
>
> **Domáci test 2026-12-12 beží na pôvodnom Redmi Note 10 Pro** (`sweet`), ktorý sa zapol
> a ARCore na ňom funguje ([predbežné výsledky](../2026-12-12-predbezne-vysledky-mapovania.md)).
> Je to to isté zariadenie ako pri doterajších meraniach, takže prijímanie odpadá.
>
> **Poučenie pre ďalší telefón:** názov na zozname nestačí. Pred kúpou alebo požičaním overiť,
> že Obchod Play ponúka na tom konkrétnom kuse „Služby Google Play pre RR“ na inštaláciu.

## Kontext

Všetky terénne čísla od `0.1.8-alpha` po `0.3.1-alpha` sú z jedného telefónu: **Xiaomi Redmi
Note 10 Pro** (M2101K6G, Android 11). Z neho je prejdená vzdialenosť −2,7 % proti pásmu
([baseline, test A](../2026-09-04-vysledky-baseline.md#test-a--prejdená-vzdialenosť-proti-pásmu)),
fit z dvoch značiek 2 – 3 cm a kurz s opakovateľnosťou okolo 0,1°
([predbežné výsledky 0.3.1](../2026-10-03-predbezne-vysledky-0.3.1.md)).

**Ten telefón je zničený a vyradený.** Treba nový, a s ním aj nové overenie, lebo drift
a chyba mierky ARCore sú vlastnosti konkrétneho zariadenia, nie appky.

Čo je k dispozícii:

| telefón | cena | ARCore |
|---|---|---|
| Xiaomi 11T Pro (doma) | zadarmo | **nie je** na [zozname](https://developers.google.com/ar/devices); je tam len 11T |
| Samsung Galaxy S10 | zadarmo / požičať | treba overiť na zozname |
| telefón z katedry | požičať | podľa toho, čo majú |
| použitý Pixel 7 / 7a / 8 / 8a | kúpiť | Googlove vlastné zariadenia |

[ADR 004](004-zariadenia-bez-arcore.md) už raz ukázal, prečo zoznam nie je formalita. Redmi 14C,
ktorý na ňom nie je, session spustil, ale tracking sa na ňom nikdy neustálil. A aj keď ARCore
na necertifikovanom telefóne beží, nemá od Googlu overenú kalibráciu kamery a IMU. Namerané
čísla potom môžu hovoriť o telefóne, nie o modeli.

## Rozhodnutie

**Najprv sa skúsi Xiaomi 11T Pro**, lebo je doma a nič nestojí: z Obchodu Play nainštalovať
*Google Play Services for AR* a pustiť FriLens. Ak Obchod inštaláciu odmietne alebo sa tracking
neustáli, ide sa na zálohy v poradí S10, telefón z katedry, použitý Pixel. Pri kúpe má Pixel
prednosť: je to Googlovo vlastné zariadenie, takže certifikácia a aktualizácie ARCore sú na
ňom najistejšie.

**Telefón sa prijme až po overení**, nie podľa toho, že appka nabehla. Overenie sú tie isté dva
testy, z ktorých sú dnešné čísla, aby sa dali priamo porovnať:

1. **8 m úsek proti pásmu**, štyri prechody ako v teste A baseline. Chyba prejdenej vzdialenosti
   má vyjsť v tom istom poriadku ako na Note 10 Pro (−2,7 %). Výrazne horšia znamená, že
   telefón meria sám seba.
2. **Zarovnanie z dvoch značiek** `M1` a `M2` v break roome. Kód značiek na to ostáva ako
   porovnávací nástroj ([ADR 012](012-poloha-z-obrazu-namiesto-znaciek.md)). Fit má dať
   chybu pri značke v centimetroch a kurz s opakovateľnosťou okolo 0,1°.

Necertifikovaný telefón (11T Pro) smie byť testovacím zariadením len vtedy, keď prejde oboma
testmi. Aj potom sa pri každom výsledku z neho píše, že certifikovaný nie je.

## Dôsledky

**Čísla z dvoch telefónov sa nemiešajú.** Každý dokument s výsledkami už má v hlavičke
`Zariadenie` a tak to aj ostane. Doterajšie merania z Note 10 Pro platia ďalej ako dataset toho
telefónu. Na novom telefóne sa ale drift meria od nuly: porovnanie behu s korekciou a bez nej
([ADR 007](007-vyuzitie-modelu-na-lokalizaciu.md)) musí mať oba behy z toho istého zariadenia.

**Mapovanie z obrazu je na výmenu menej citlivé než drift.** Póza z ARCore je pri výpočte mapy
len počiatočný odhad a mapu dopočíta COLMAP ([ADR 012](012-poloha-z-obrazu-namiesto-znaciek.md)).
Kalibrácia telefónu sa tam prejaví hlavne v intrinzikách kamery, ktoré sa dajú dopočítať tiež.

**Test doma nečaká na prijatie telefónu, stačí, že trackuje.** Mapovanie bytu a druhý
prechod porovnávajú výsledok s ARCore v tom istom behu, takže certifikácia na ňom nezáleží.
Na fakulte už áno.

## Nezvolené

**Kúpiť nový telefón hneď.** Možno zbytočný výdavok, kým sa nevyskúša, čo je doma zadarmo.
Overenie (dva testy vyššie) treba spraviť pri každom telefóne, takže kúpou sa nič neušetrí.

**Prijať 11T Pro bez overenia, lebo je „skoro 11T“.** Iný fotoaparát a iná kalibrácia. Práve
tento prípad ADR 004 opisuje.

## Súvisiace

- [ADR 004 — Zariadenia bez ARCore](004-zariadenia-bez-arcore.md): prečo zoznam podporovaných
  zariadení nie je formalita.
- [Výsledky baseline](../2026-09-04-vysledky-baseline.md): test A, ktorý sa opakuje.
- [ADR 012 — Poloha z obrazu namiesto značiek](012-poloha-z-obrazu-namiesto-znaciek.md).
