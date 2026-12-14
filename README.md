# AIS Armada

Visor tipo ECDIS de los buques de la Armada Argentina que transmiten AIS.
Carta con simbología aproximada a IHO S-52 (paletas día, crepúsculo y noche),
blancos AIS según IEC 62288, derrota pasada, alertas y bases, puertos y bases antárticas.

- **Datos:** Open Waters AIS (https://openwaters.io/ais/), uso personal.
  En la app se consulta la API pública directamente; dentro de Claude, el conector.
- **No apto para navegación.**

## Cómo se genera el APK

Cada cambio en la rama `main` dispara el flujo **Compilar APK** (GitHub Actions).
El APK queda en **Releases** (`AIS-Armada.apk`). Todas las versiones se firman
con la misma clave (`resources/android/debug.keystore`), así que se actualizan
encima sin desinstalar.

## Estructura

- `www/` — la app (HTML + Leaflet local).
- `resources/android/` — íconos y clave de firma.
- `capacitor.config.json` — configuración de Capacitor (CapacitorHttp activo).
