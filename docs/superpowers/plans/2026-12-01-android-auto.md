# Android Auto (app only, no add-on change expected)

Branch `android-auto`. Dario wants:
1. a "Chiama casa" icon on the Android Auto home screen that places the outgoing call (`POST /api/calls/outgoing`, same flow as the phone button);
2. when home calls him while driving, the call shows on the car display with answer/decline, and audio + mic go through the car;
3. the same car audio routing for calls he places.

The app is sideloaded (not from Play): Android Auto shows it only with AA developer settings → "Unknown sources". Document that in the README (Italian).

## Step 0: verify what is possible (write findings into this file before coding)
- Car App Library (`androidx.car.app:app`, latest stable at least 2 weeks old): which categories a sideloaded app can use for a launcher icon on AA. Candidates: `androidx.car.app.category.CALLING` (calling apps) or `androidx.car.app.category.IOT`. Pick the one AA supports for this use; prefer CALLING if available and stable.
- Calls in the car: today calls are a self-managed ConnectionService (PhoneAccount without CALL_PROVIDER, see `service/HACallConnection*`) and outgoing calls skip Telecom (fallback path). Find out what makes AA show and route a VoIP call: e.g. Jetpack `androidx.core:core-telecom` (`CallsManager`), or self-managed calls with the right capabilities and Bluetooth audio routing. Read library sources/docs available through Gradle; do not guess.
- If something is not achievable for a sideloaded app, say so plainly and implement the rest.

## Step 1: car app
- `CarAppService` + `Session` + a single `Screen` (Italian): a big "Chiama casa" action; while a call is active show its state and a "Riattacca" action. Minimum Car API level as low as the library allows. Declare the service, category and `automotive_app_desc.xml` in the manifest.
- Tapping "Chiama casa" uses the same outgoing flow (backend route, ringback, audio) without needing the phone screen; the call must work with the phone locked in a pocket.

## Step 2: calls through Telecom/the car
- Route outgoing and incoming calls so AA shows them and audio uses the car (per Step 0 findings). Keep the existing phone UI working when not in the car. Do not break incoming-call answering, the lock-screen full-screen intent, or the confirmation gate.

## Tests
- Unit tests where similar logic is tested; `./gradlew.bat testDebugUnitTest assembleDebug` must pass. Manual verification happens in Dario's car.
