using UnityEngine;
using UnityEngine.UIElements;
using UnityEngine.XR.ARFoundation;
using UnityEngine.XR.ARSubsystems;

namespace FriLens
{
    /// <summary>
    /// Reads the state of the test and hands it to <see cref="DiagnosticsHudView"/>.
    ///
    /// Without numbers on screen the test degrades into "it looked a bit off", which answers
    /// nothing. Every row exists because reading the result depends on it: tracking state says
    /// whether a jump was drift or a lost session, distance walked is the axis drift grows
    /// along, and the alignment's sample spread separates a real offset at the marker from
    /// tracker noise.
    ///
    /// This class knows what the numbers mean; the view knows how they look. Neither knows the
    /// other's job.
    /// </summary>
    [RequireComponent(typeof(UIDocument))]
    public class DiagnosticsHud : MonoBehaviour
    {
        [SerializeField] SessionModeController m_Mode;
        [SerializeField] MarkerAlignment m_Alignment;
        [SerializeField] CameraTravel m_Travel;
        [SerializeField] SessionLogger m_Logger;
        [SerializeField] ProvisionalPlacement m_Placement;
        [SerializeField] TrackingContinuity m_Continuity;
        [SerializeField] FloorProbe m_FloorProbe;
        [SerializeField] AlignmentConfidence m_Confidence;
        [SerializeField] MappingCapture m_Capture;
        [SerializeField] LiveMap m_Live;

        [Tooltip("Everything the overlay button switches off, so you can see what is under it. "
            + "Floor and walls; the ceiling has its own switch.")]
        [SerializeField] Renderer[] m_Overlays;

        [Tooltip("Kept apart from the rest because it is the one piece that can fill the screen. "
            + "A ceiling drawn overhead hides the camera image, which is what is being judged.")]
        [SerializeField] Renderer m_Ceiling;

        [Tooltip("Seconds of SessionInitializing after which the HUD stops waiting politely and "
            + "says the session is stuck.")]
        [SerializeField] float m_InitializingPatienceSeconds = 20f;

        DiagnosticsHudView m_View;

        /// <summary>
        /// Jeden blok pre všetky prekryvy. Alokovať ho po snímkoch by bolo zbytočné a Unity ho
        /// aj tak len kopíruje do rendereru.
        ///
        /// Vzniká až pri prvom použití, nie v inicializátore poľa: Unity zakazuje vyrobiť
        /// <see cref="MaterialPropertyBlock"/> v konštruktore MonoBehaviour a hodí na to výnimku
        /// pri každom vzniku komponentu. Skompiluje sa to, takže to chytí až beh.
        /// </summary>
        MaterialPropertyBlock m_OverlayTint;

        /// <summary>
        /// Pôvodné farby prekryvov, odčítané raz zo zdieľaných materiálov.
        ///
        /// Bez nich sa stlmenie nedá spraviť: property block prepisuje celú hodnotu, takže
        /// zapísať doň šedú by zahodilo aj farbu aj priehľadnosť. Steny majú alfu 0,3 a nav
        /// plocha 0,35, a nepriehľadný prekryv zavrie testujúceho do krabice — presne to,
        /// proti čomu boli spravené priesvitné.
        /// </summary>
        Color[] m_OverlayBaseColors;

        static readonly int BaseColorId = Shader.PropertyToID("_BaseColor");

        int m_MarkCount;
        bool m_LiveShown;

        /// <summary>
        /// Whether the ceiling is wanted at all, as opposed to hidden along with everything else.
        /// Two switches, so hiding the overlay and bringing it back does not silently turn the
        /// ceiling on for somebody who had deliberately turned it off.
        /// </summary>
        bool m_CeilingWanted;
        float m_InitializingSince = -1f;
        SessionModeController.SessionMode m_ShownMode = (SessionModeController.SessionMode)(-1);

        void OnDisable()
        {
            if (m_View != null)
            {
                m_View.Reanchor -= OnReanchor;
                m_View.Mark -= OnMark;
                m_View.Drop -= OnDrop;
                m_View.EyeHeightAdjusted -= OnEyeHeightAdjusted;
                m_View.OverlayToggled -= OnOverlayToggled;
                m_View.CeilingToggled -= OnCeilingToggled;
                m_View.TargetCycled -= OnTargetCycled;
                m_View.RecordToggled -= OnRecordToggled;
                m_View.MapToggled -= OnMapToggled;
                m_View = null;
            }

            if (m_Alignment != null)
            {
                m_Alignment.Aligned -= OnAligned;
                m_Alignment.MarkerSettled -= OnMarkerSettled;
            }
        }

        /// <summary>
        /// Builds the view on the first frame the document has actually been populated.
        ///
        /// UIDocument fills its root in its own OnEnable, and the order between two components
        /// on the same object is not defined. Constructing eagerly would work most of the time
        /// and throw on the times it did not, which is the worst of both.
        /// </summary>
        bool EnsureView()
        {
            if (m_View != null)
                return true;

            var root = GetComponent<UIDocument>().rootVisualElement;
            if (root == null || root.Q("hud-root") == null)
                return false;

            m_View = new DiagnosticsHudView(root);
            m_View.Reanchor += OnReanchor;
            m_View.Mark += OnMark;
            m_View.Drop += OnDrop;
            m_View.EyeHeightAdjusted += OnEyeHeightAdjusted;
            m_View.OverlayToggled += OnOverlayToggled;
            m_View.CeilingToggled += OnCeilingToggled;
            m_View.TargetCycled += OnTargetCycled;
            m_View.RecordToggled += OnRecordToggled;
            m_View.MapToggled += OnMapToggled;

            m_View.SetCeilingVisible(m_CeilingWanted);
            m_View.SetRecording(m_Logger != null && m_Logger.IsRecording);
            m_View.SetMapping(false, 0);

            // Od 0.3.2 compact nesie riadok zarovnania aj pätičku, takže je to režim na test.
            // Full zakrýva kameru a je na ladenie.
            m_View.SetCompact(true);
            ShowTarget();

            if (m_FloorProbe != null)
                m_View.SetEyeHeight(m_FloorProbe.EyeHeightMeters);

            if (m_Overlays != null && m_Overlays.Length > 0 && m_Overlays[0] != null)
                m_View.SetOverlayVisible(m_Overlays[0].enabled);

            if (m_Alignment != null)
            {
                m_Alignment.Aligned += OnAligned;
                m_Alignment.MarkerSettled += OnMarkerSettled;
            }

            // A freshly built view shows whatever the UXML declared, so push the mode through
            // even if it has not changed since last frame.
            m_ShownMode = (SessionModeController.SessionMode)(-1);
            return true;
        }

        void Update()
        {
            if (!EnsureView())
                return;

            UpdateMode();
            UpdateTracking();
            UpdateMarker();
            UpdateAlignment();
            ApplyOverlayTrust();
            UpdateReanchorButton();
            UpdateTravel();
            UpdateDevice();
            UpdateLog();
            UpdateMapping();
        }

        void UpdateMode()
        {
            if (m_Mode == null || m_ShownMode == m_Mode.Mode)
                return;

            m_ShownMode = m_Mode.Mode;

            m_View.SetMode(m_ShownMode switch
            {
                SessionModeController.SessionMode.Ar => HudMode.Ar,
                SessionModeController.SessionMode.Preview => HudMode.Preview,
                _ => HudMode.Checking
            }, m_Mode.Explanation);
        }

        void UpdateTracking()
        {
            if (m_Mode != null && m_Mode.Mode == SessionModeController.SessionMode.Preview)
                return;

            var state = ARSession.state;
            var reason = ARSession.notTrackingReason;

            // A session that never leaves SessionInitializing reports no failure at all —
            // notTrackingReason stays None because nothing went wrong, tracking simply never
            // converges. Shown as a plain warning it looks like "still working on it" forever.
            // After a while it is a finding, and the HUD should say so on its own rather than
            // needing a CSV pulled off the phone to notice.
            if (state == ARSessionState.SessionInitializing)
            {
                if (m_InitializingSince < 0f)
                    m_InitializingSince = Time.time;
            }
            else
            {
                m_InitializingSince = -1f;
            }

            if (state == ARSessionState.SessionTracking)
            {
                m_View.SetRow(HudRow.Tracking, "tracking", ValueState.Ok);
                return;
            }

            var stuckFor = m_InitializingSince < 0f ? 0f : Time.time - m_InitializingSince;
            if (stuckFor > m_InitializingPatienceSeconds)
            {
                m_View.SetRow(HudRow.Tracking, $"stuck initializing {stuckFor:F0} s", ValueState.Bad);
                return;
            }

            // What the tester needs is the remedy, not the enum. ARCore's own guidance is to turn
            // a failure into an instruction — the reason is kept alongside it because this is a
            // measuring instrument and the log has to stay readable against the screen.
            var advice = TrackingAdvice.For(reason);
            if (reason != NotTrackingReason.None)
                m_View.SetRow(HudRow.Tracking,
                    advice.Length > 0 ? advice : $"{state} · {reason}",
                    TrackingAdvice.IsActionable(reason) ? ValueState.Bad : ValueState.Warn);
            else
                m_View.SetRow(HudRow.Tracking, state.ToString(), ValueState.Warn);
        }

        void UpdateMarker()
        {
            if (m_Alignment == null || InPreview)
                return;

            var marker = m_Alignment.TrackedMarker;
            if (marker == null)
            {
                // Naming the wanted marker rather than saying "none" answers the question the
                // tester actually has while standing in front of a marker and seeing nothing
                // happen: whether the app is looking for this one or for the other one.
                var wanted = ShortName(m_Alignment.TargetImageName);
                m_View.SetRow(HudRow.Marker,
                    wanted.Length > 0 ? wanted + " not in view" : "none in view",
                    ValueState.Idle);
                return;
            }

            var tracking = marker.trackingState == TrackingState.Tracking;
            var seen = ShortName(m_Alignment.TrackedImageName);
            m_View.SetRow(HudRow.Marker,
                tracking ? seen + " in view" : seen + " · " + marker.trackingState,
                tracking ? ValueState.Ok : ValueState.Warn);
        }

        void UpdateAlignment()
        {
            if (InPreview)
                return;

            // In a live test nothing is aligned to markers, so neither the marker state nor
            // "unverified until the next alignment" means anything: the next answer is the check.
            if (m_Live != null && m_Live.IsOn)
            {
                ShowLivePosition();
                return;
            }

            // A tracking loss outranks everything else this row could say. If ARCore lost its place
            // and failed to find it again, the overlay is wrong by however far the tester moved
            // while blind, there is no jump in the log to show it, and on screen it looks exactly
            // like the model being inaccurate. Saying "aligned 90 s ago" over that would be a lie
            // of omission about the one number the whole test produces.
            if (m_Continuity != null && !m_Continuity.IsVerified)
            {
                var losses = m_Continuity.Losses;
                m_View.SetRow(HudRow.Alignment,
                    $"unverified · {losses} loss{(losses == 1 ? "" : "es")} {m_Continuity.BlindSeconds:F0} s",
                    ValueState.Bad);

                // Compact hides this row, and this is the one warning that must not be hidden.
                m_View.SetAlert(true);
                return;
            }

            m_View.SetAlert(false);

            // Checked after the warning rather than before it: the continuity flag does not
            // depend on an alignment existing, and an unassigned reference here must not be able
            // to swallow the one message that matters.
            if (m_Alignment == null)
                return;

            switch (m_Alignment.State)
            {
                case MarkerAlignment.AlignmentState.Sampling:
                    var samplingOn = ShortName(m_Alignment.TrackedImageName);
                    if (samplingOn.Length == 0)
                        samplingOn = ShortName(m_Alignment.TargetImageName);

                    // Čaká sa na ustálenie značky. Bez rady by „sampling 0/30" stál a vyzeral
                    // ako zaseknutý — pomôže len pohyb telefónu do strany, nie čakanie.
                    if (m_Alignment.WaitingForSettle)
                    {
                        m_View.SetRow(HudRow.Alignment,
                            $"{samplingOn} · pohni do strany "
                            + $"{m_Alignment.SettleSweepDegrees(m_Alignment.TrackedImageName):F0}/"
                            + $"{m_Alignment.SettleMinSweepDegrees:F0}°",
                            ValueState.Warn);
                        break;
                    }

                    m_View.SetRow(HudRow.Alignment,
                        samplingOn.Length > 0
                            ? $"sampling {samplingOn} {m_Alignment.SamplesCollected}/{m_Alignment.SampleTarget}"
                            : $"sampling {m_Alignment.SamplesCollected}/{m_Alignment.SampleTarget}",
                        ValueState.Warn);
                    break;

                case MarkerAlignment.AlignmentState.Aligned:
                    // Which marker it was aligned from belongs on this row rather than in the log
                    // alone: with two markers on one wall, an overlay that jumps when you
                    // re-anchor is either the model's error or the wrong marker, and the row is
                    // the only thing on screen that tells the two apart.
                    var from = ShortName(m_Alignment.AlignedImageName);

                    // Z koľkých značiek fit vznikol. Jedna znamená, že kurz prišiel z natočenia
                    // značky a nesie jeho šum; dve a viac, že prišiel z ich polôh. Je to rozdiel
                    // medzi metrami a centimetrami a na obrazovke to inak nevidno.
                    var markers = m_Alignment.FitMarkerCount > 1
                        ? $" · {m_Alignment.FitMarkerCount} značky"
                        : " · 1 značka";

                    // Dôvera sa pripája k tomu istému riadku namiesto vlastného: keď je plná,
                    // nemá čo zaberať miesto, a keď nie je, patrí presne sem.
                    var trust = m_Confidence != null && m_Confidence.Reason.Length > 0
                        ? " · " + m_Confidence.Reason
                        : "";

                    m_View.SetRow(HudRow.Alignment,
                        (from.Length > 0 ? from + " · " : "")
                        + $"{m_Alignment.TimeSinceAlignment:F0} s ago · "
                        + $"±{m_Alignment.SampleSpreadMeters * 100f:F1} cm"
                        + markers + trust,
                        m_Confidence != null && m_Confidence.Trust <= 0f ? ValueState.Warn : ValueState.Ok);
                    break;

                default:
                    // "none" read as a blank on the phone. The row has to say what the state
                    // costs the tester: an unanchored overlay is scenery, and the offsets you
                    // can see between it and the wall are not measurements of anything.
                    m_View.SetRow(HudRow.Alignment,
                        m_Placement != null && m_Placement.IsProvisional
                            ? "dropped, not measured"
                            : "waiting for marker",
                        ValueState.Idle);
                    break;
            }
        }

        void ShowLivePosition()
        {
            if (!m_LiveShown)
            {
                // The building model has nothing to sit on here and would only hide the map's
                // points. The overlay button brings it back.
                m_LiveShown = true;
                m_View.SetRowLabel(HudRow.Alignment, "Poloha");
                m_View.SetAlert(false);
                m_View.SetOverlayVisible(false);
                OnOverlayToggled(false);
            }

            if (!m_Live.IsConnected)
                m_View.SetRow(HudRow.Alignment, "bez notebooku", ValueState.Bad);
            else if (m_Live.Missed > 0)
                m_View.SetRow(HudRow.Alignment, $"nenájdená {m_Live.Missed}×", ValueState.Warn);
            else if (m_Live.IsPlaced)
                m_View.SetRow(HudRow.Alignment, $"{m_Live.Inliers} bodov · {m_Live.Delay:F1} s", ValueState.Ok);
            else
                m_View.SetRow(HudRow.Alignment,
                    m_Capture != null && m_Capture.IsCapturing ? "čakám na odpoveď" : "zapni map", ValueState.Idle);
        }

        /// <summary>
        /// Decides whether re-anchoring is possible at all, and says why when it is not.
        ///
        /// Two things have to be true: an AR session, and at least one reference image for ARCore
        /// to recognise. The second was the trap. With an empty library the button looked ready,
        /// collected no samples and timed out after two seconds — which reads as a broken
        /// alignment rather than as "the markers have not been made yet".
        /// </summary>
        void UpdateReanchorButton()
        {
            if (m_Mode == null || m_Mode.Mode != SessionModeController.SessionMode.Ar)
            {
                m_View.SetReanchorAvailable(false, "no AR session");
                return;
            }

            if (m_Alignment == null || m_Alignment.ReferenceImageCount == 0)
            {
                m_View.SetReanchorAvailable(false, "no markers yet");
                return;
            }

            m_View.SetReanchorAvailable(true);
        }

        void UpdateTravel()
        {
            if (m_Travel == null || InPreview)
                return;

            if (!m_Travel.HasOrigin)
            {
                m_View.SetWalked(0f, ValueState.Idle);
                m_View.SetWalkedNote("");
                m_View.SetRow(HudRow.FromMarker, "—", ValueState.Idle);
                return;
            }

            // Warn rather than bad when the session is not tracking: the figure is stale, not
            // wrong, and painting it red during the ordinary few seconds before tracking starts
            // would cry wolf every single run.
            var tracking = ARSession.state == ARSessionState.SessionTracking;

            // The raw sum rides under the headline figure rather than replacing it. Seeing both
            // is what turns "the distance looks too high" into a number: the gap is the hand
            // movement and tracker noise that the resampled figure leaves out, and a tester who
            // watches it grow while standing still learns more about the method in ten seconds
            // than the documentation can tell them.
            m_View.SetWalked(m_Travel.DistanceWalked, tracking ? ValueState.Ok : ValueState.Warn);

            // The probe figures ride on the same line rather than getting a row of their own.
            // In compact mode this line is one of the two things still on screen, and it is
            // where the floor test has to be readable — that test is run while walking.
            var note = $"raw {m_Travel.PathRawMeters:F1} m";
            if (m_FloorProbe != null && m_FloorProbe.Count > 0)
            {
                // The offset is live rather than a per-drop record, because that is how it gets
                // used: stand upright over a disc and this number says how far the camera thinks
                // the floor has moved since it was locked.
                note += $" · {m_FloorProbe.Count} probe{(m_FloorProbe.Count == 1 ? "" : "s")}";
                note += m_FloorProbe.LastSource == FloorProbe.FloorSource.NavMesh
                    ? $" · model {m_FloorProbe.LastNavGapMeters * 100f:+0;-0;0} cm"
                    : $" · floor {m_FloorProbe.FloorOffsetMeters * 100f:+0;-0;0} cm";
            }

            m_View.SetWalkedNote(note);

            // The row is named for what it is actually measuring. Until a marker has been aligned
            // to, the distance is from wherever counting happened to start — which is a fact
            // about the tracker, not about the building, and calling it "from marker" invited
            // exactly the wrong reading of every run so far.
            var aligned = m_Alignment != null
                && m_Alignment.State == MarkerAlignment.AlignmentState.Aligned;
            m_View.SetRowLabel(HudRow.FromMarker, aligned ? "From marker" : "From start");

            // Jumps ride along on the straight-line row because they are the same kind of fact:
            // how much of what you are looking at came from the tracker rather than from walking.
            var jumps = m_Travel.RelocalisationJumps;
            if (jumps > 0)
                m_View.SetRow(HudRow.FromMarker,
                    $"{m_Travel.DistanceFromOrigin:F1} m · {jumps} jump{(jumps == 1 ? "" : "s")} "
                    + $"{m_Travel.JumpedMeters:F1} m",
                    ValueState.Warn);
            else
                m_View.SetRow(HudRow.FromMarker, $"{m_Travel.DistanceFromOrigin:F1} m", ValueState.Ok);
        }

        /// <summary>
        /// Hardware ARCore needs, read straight off the device.
        ///
        /// Motion tracking is visual-inertial: without a gyroscope ARCore can open the camera and
        /// still never initialise, which on screen is indistinguishable from a session that is
        /// merely slow. Naming the missing part turns a mystery into a fact.
        /// </summary>
        void UpdateDevice()
        {
            if (!SystemInfo.supportsGyroscope)
                m_View.SetRow(HudRow.Device, "no gyroscope", ValueState.Bad);
            else if (!SystemInfo.supportsAccelerometer)
                m_View.SetRow(HudRow.Device, "no accelerometer", ValueState.Bad);
            else
                m_View.SetRow(HudRow.Device, "gyro + accel", ValueState.Ok);
        }

        void UpdateLog()
        {
            if (m_Logger == null)
                return;

            if (string.IsNullOrEmpty(m_Logger.FilePath))
                m_View.SetLogNotWriting();
            else
                m_View.SetLog(System.IO.Path.GetFileName(m_Logger.FilePath),
                    m_Logger.RowsWritten, m_MarkCount);
        }

        bool InPreview => m_Mode != null && m_Mode.Mode == SessionModeController.SessionMode.Preview;

        /// <summary>
        /// Turns a reference image name into something that fits on a button: "frilens-M1" is
        /// what the library calls it, "M1" is what is written on the printed sheet and what the
        /// tester is holding.
        /// </summary>
        static string ShortName(string imageName) => MarkerAlignment.ShortName(imageName);

        /// <summary>
        /// Steps which marker the next alignment is allowed to come from.
        ///
        /// The two markers in the break room are 6.79 m apart on the same wall and both fit in
        /// the camera from across the room. Left to itself the app would align to whichever
        /// ARCore reported first, and the whole point of two markers — that the gap between the
        /// alignment each one gives is the model's error along that wall — needs to know which
        /// one produced which alignment.
        /// </summary>
        void OnTargetCycled()
        {
            if (m_Alignment == null)
                return;

            var target = m_Alignment.CycleTarget();
            ShowTarget();
            m_Logger?.MarkEvent(target.Length > 0 ? "target " + ShortName(target) : "target any");
        }

        void ShowTarget()
        {
            var target = m_Alignment != null ? m_Alignment.TargetImageName : "";
            m_View.SetTargetLabel(target.Length > 0 ? ShortName(target) : "any", target.Length > 0);
        }

        void OnRecordToggled()
        {
            if (m_Logger == null)
                return;

            m_View.SetRecording(m_Logger.SetRecording(!m_Logger.IsRecording));
        }

        void OnMapToggled()
        {
            if (m_Capture == null)
                return;

            m_Capture.SetCapturing(!m_Capture.IsCapturing);
            UpdateMapping();
        }

        void UpdateMapping()
        {
            if (m_Capture != null)
                m_View.SetMapping(m_Capture.IsCapturing, m_Capture.SavedCount);
        }

        /// <summary>
        /// Zapíše, kedy sa značka ustálila. V surovom zázname sa potom dá pozrieť, či póza pred
        /// týmto okamihom naozaj ležala inde než po ňom — teda či brána robí to, čo má.
        /// </summary>
        void OnMarkerSettled(string imageName, float seconds, float sweepDegrees)
        {
            m_Logger?.MarkEvent(string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "settled {0} after {1:F1} s; sweep {2:F0} deg", ShortName(imageName), seconds, sweepDegrees));
        }

        void OnReanchor()
        {
            m_Alignment?.Realign();
            m_Logger?.MarkEvent("realign-requested");
        }

        /// <summary>
        /// Distance walked restarts here, not at the button press: the sample burst takes a
        /// moment and whatever is walked during it belongs to the alignment being applied.
        /// </summary>
        void OnAligned()
        {
            m_Travel?.RestartFrom();

            // A marker seen and averaged does not depend on ARCore's map, so it settles whatever
            // question a tracking loss had opened. This is the only thing that clears the flag.
            m_Continuity?.MarkVerified();

            // The marker's name is the whole value of the row afterwards: two alignments in one
            // log are only comparable if it says which marker each came from.
            var from = ShortName(m_Alignment != null ? m_Alignment.AlignedImageName : "");
            var label = from.Length > 0 ? "aligned on " + from : "aligned";

            // Both poses the alignment turned on, written as axes rather than euler angles.
            // Euler needs an order and a convention to read back; three basis vectors do not, and
            // the question they answer is which axis of a tracked image the surface normal comes
            // out of — the one thing the marker anchors were set up from a simulator's authoring
            // rule rather than from the provider running on the phone.
            //
            // On a vertical wall the two possible answers cannot be confused: the paper's own
            // "up" is vertical, so whichever of img-up and img-fwd comes out near (0 1 0) is the
            // one pointing up the wall, and the other is the surface normal.
            if (m_Alignment != null)
            {
                var image = m_Alignment.LastMeasuredPose;
                var root = m_Alignment.LastRootPose;

                label += "; img pos " + Axis(image.position)
                    + "; img up " + Axis(image.rotation * Vector3.up)
                    + "; img fwd " + Axis(image.rotation * Vector3.forward)
                    + "; root pos " + Axis(root.position)
                    + "; root up " + Axis(root.rotation * Vector3.up)
                    + "; root fwd " + Axis(root.rotation * Vector3.forward)

                    // How far gravity had to stand the alignment up. It is the marker's tilt
                    // error in one number, so the row says what the correction was worth rather
                    // than hiding it. Fit z dvoch a viac značiek je vzpriamený z konštrukcie,
                    // takže tam vyjde nula a je to tak správne.
                    + "; levelled " + Number(m_Alignment.LevelledDegrees) + " deg"

                    // Z koľkých značiek fit vznikol. Jedna znamená kurz z natočenia so všetkým
                    // jeho šumom, dve a viac kurz z ich polôh.
                    + "; markers " + m_Alignment.FitMarkerCount

                    // Najväčší zvyšok fitu. -1 znamená, že sústava nebola preurčená a zvyšok
                    // neexistuje; nula by na tom mieste vyzerala ako dokonalý fit.
                    + "; residual " + Number(m_Alignment.FitWorstResidualMeters)
                    + " on " + (m_Alignment.FitWorstResidualImage.Length > 0
                        ? ShortName(m_Alignment.FitWorstResidualImage) : "-")

                    // Rozdiel nameranej a modelovej dĺžky spojnice dvoch značiek. To nie je
                    // chyba zarovnania, to je chyba modelu na tom úseku steny.
                    + "; baseline " + Number(m_Alignment.FitBaselineErrorMeters)

                    // O koľko sa prekryv posunul oproti predošlému fitu, teda drift nazbieraný
                    // medzitým. V navigačnom režime je to jediné miesto, kde sa dá prečítať,
                    // lebo útek sa priebežne maže.
                    + "; correction " + Number(m_Alignment.LastCorrectionMeters)

                    // Kurz rootu ako jedno číslo. Test E sa číta ako rozptyl kurzu a z osi
                    // `root fwd` by sa musel prepočítavať ručne.
                    + "; root yaw " + Number(Yaw(root.rotation)) + " deg"

                    // Ktoré observácie išli do fitu, s vekom a rozptylom.
                    + "; inputs " + m_Alignment.FitInputs

                    // Čo ARCore v tej chvíli hlásil o značkách. Odpovedá na „boli obe v zábere?".
                    + "; seen " + m_Alignment.SeenImagesSummary()

                    + "; burst " + (m_Alignment.LastBurstAccepted ? "accepted" : "rejected-spread")

                    // Zamietnutie bránou kvality, ak nastalo. Bez neho je `markers 1` dvojznačné.
                    + (m_Alignment.RejectedFitErrorMeters >= 0f
                        ? "; gate-rejected " + Number(m_Alignment.RejectedFitErrorMeters)
                            + " > " + Number(m_Alignment.RejectedFitAllowedMeters)
                        : "")

                    + "; target " + (m_Alignment.TargetImageName.Length > 0
                        ? ShortName(m_Alignment.TargetImageName) : "any")
                    + "; policy " + m_Alignment.Policy;
            }

            m_Logger?.MarkEvent(label);
        }

        /// <summary>
        /// A vector for an event label: invariant culture and spaces, because the log is a CSV
        /// and this device writes a decimal comma.
        /// </summary>
        static string Axis(Vector3 value)
        {
            var culture = System.Globalization.CultureInfo.InvariantCulture;
            return value.x.ToString("F3", culture)
                + " " + value.y.ToString("F3", culture)
                + " " + value.z.ToString("F3", culture);
        }

        /// <summary>
        /// Jedno číslo do menovky udalosti. Rovnaký dôvod ako <see cref="Axis"/>: telefón píše
        /// desatinnú čiarku a log je CSV.
        /// </summary>
        static float Yaw(Quaternion rotation)
        {
            var forward = rotation * Vector3.forward;
            return Mathf.Atan2(forward.x, forward.z) * Mathf.Rad2Deg;
        }

        static string Number(float value) =>
            value.ToString("F4", System.Globalization.CultureInfo.InvariantCulture);

        void OnOverlayToggled(bool visible)
        {
            ApplyOverlayVisibility(visible);
            m_Logger?.MarkEvent(visible ? "overlay-shown" : "overlay-hidden");
        }

        /// <summary>
        /// Turns the ceiling on or off without touching the rest.
        ///
        /// It gets its own switch because it is the only part that can hide the camera image
        /// completely: in a corridor the ceiling is two metres over your head and fills the
        /// screen. Most of a run is spent with it off.
        /// </summary>
        void OnCeilingToggled(bool wanted)
        {
            m_CeilingWanted = wanted;
            ApplyOverlayVisibility(m_View.OverlayVisible);
            m_Logger?.MarkEvent(wanted ? "ceiling-shown" : "ceiling-hidden");
        }

        void ApplyOverlayVisibility(bool visible)
        {
            if (m_Overlays != null)
                foreach (var renderer in m_Overlays)
                    if (renderer != null)
                        renderer.enabled = visible;

            // The ceiling needs both: the overlay showing at all, and somebody having asked for it.
            if (m_Ceiling != null)
                m_Ceiling.enabled = visible && m_CeilingWanted;
        }

        /// <summary>
        /// Stlmí prekryv, keď mu už netreba veriť.
        ///
        /// Neskrýva ho: zmiznutie by v teréne vyzeralo ako pád aplikácie a mlčky by zobralo
        /// možnosť pozrieť sa, ako veľmi je vedľa — čo je pri meraní tá zaujímavá informácia.
        /// Zošednutie hovorí to isté a nechá to vidieť.
        ///
        /// Ide to cez <see cref="MaterialPropertyBlock"/>, nie cez materiál: materiály prekryvov
        /// sú zdieľané assety a zápis do nich by prežil ukončenie hry a zmenil súbor v projekte.
        /// </summary>
        void ApplyOverlayTrust()
        {
            if (m_Overlays == null || m_Confidence == null)
                return;

            m_OverlayTint ??= new MaterialPropertyBlock();

            if (m_OverlayBaseColors == null)
            {
                m_OverlayBaseColors = new Color[m_Overlays.Length];
                for (var i = 0; i < m_Overlays.Length; i++)
                    m_OverlayBaseColors[i] = m_Overlays[i] != null
                        && m_Overlays[i].sharedMaterial != null
                        && m_Overlays[i].sharedMaterial.HasProperty(BaseColorId)
                            ? m_Overlays[i].sharedMaterial.GetColor(BaseColorId)
                            : Color.white;
            }

            // Nikdy až do čierna. Prekryv má aj bez dôvery ostať čitateľný, len zjavne utlmený.
            var tint = Mathf.Lerp(0.35f, 1f, m_Confidence.Trust);

            for (var i = 0; i < m_Overlays.Length; i++)
            {
                var renderer = m_Overlays[i];
                if (renderer == null)
                    continue;

                // Stlmí sa len jas. Alfa ostáva materiálu: priehľadnosť nie je vec dôvery
                // a stmavnutie sa dá prečítať aj bez toho, aby prekryv zhustol.
                var original = m_OverlayBaseColors[i];
                var dimmed = new Color(
                    original.r * tint, original.g * tint, original.b * tint, original.a);

                renderer.GetPropertyBlock(m_OverlayTint);
                m_OverlayTint.SetColor(BaseColorId, dimmed);
                renderer.SetPropertyBlock(m_OverlayTint);
            }
        }

        /// <summary>
        /// Puts a disc on the floor below the camera and records where.
        ///
        /// The position goes into the log because the disc itself is only evidence while you are
        /// standing next to it. Afterwards the number is what says whether the fourth disc landed
        /// at the same height as the first.
        /// </summary>
        void OnDrop()
        {
            if (m_FloorProbe == null)
                return;

            m_FloorProbe.Drop();

            // Invariant culture, because this string ends up in a CSV field. On a Slovak phone
            // the default formatter writes "1,70", and that comma split the column in the first
            // run that used this button.
            // Which source placed the disc is the first thing to know when reading it back. A
            // disc on the nav mesh says something about the model; one placed by height says
            // something about the tracker. They are not the same measurement.
            // Each source gets the number that means something for it. Logging the height mode's
            // offset next to a nav mesh drop produced "floor offset 0.0 cm" while the floor was
            // still unknown, and a mix of two references once it was — a figure that looked like
            // a measurement and was not one.
            var culture = System.Globalization.CultureInfo.InvariantCulture;
            var onNav = m_FloorProbe.LastSource == FloorProbe.FloorSource.NavMesh;

            m_Logger?.MarkEvent(onNav
                ? string.Format(culture, "probe-{0} via navmesh; eye {1:F2} m; model floor {2:F1} cm below height",
                    m_FloorProbe.Count, m_FloorProbe.EyeHeightMeters, m_FloorProbe.LastNavGapMeters * 100f)
                : string.Format(culture, "probe-{0} via height; eye {1:F2} m; floor offset {2:F1} cm",
                    m_FloorProbe.Count, m_FloorProbe.EyeHeightMeters, m_FloorProbe.FloorOffsetMeters * 100f));
        }

        /// <summary>
        /// Retunes how far below the camera the floor is assumed to be, and says so in the log.
        ///
        /// This throws away the locked floor, so the next drop sets it again. Anything already on
        /// the floor stays where it was: those discs are anchored to physical places and moving
        /// them to match a new guess would destroy the very thing they were dropped to show.
        /// </summary>
        void OnEyeHeightAdjusted(float delta)
        {
            if (m_FloorProbe == null)
                return;

            m_FloorProbe.AdjustEyeHeight(delta);
            m_View.SetEyeHeight(m_FloorProbe.EyeHeightMeters);

            m_Logger?.MarkEvent(string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "eye-height {0:F2} m", m_FloorProbe.EyeHeightMeters));
        }

        /// <summary>
        /// Drops a numbered marker into the log. Pressed at each measuring point on the walk so a
        /// photograph taken there can be matched to a row afterwards.
        /// </summary>
        void OnMark()
        {
            m_MarkCount++;
            m_Logger?.MarkEvent($"mark-{m_MarkCount}");
            if (m_Live != null && m_Live.IsPlaced)
            {
                // A row of its own: frilens_eval.py recognises a mark by the whole label.
                var camera = m_Live.CameraInMap;
                m_Logger?.MarkEvent($"mark-in-map {m_MarkCount}; pos {Axis(camera.position)}; "
                    + $"euler {Axis(camera.rotation.eulerAngles)}; missed {m_Live.Missed}");
            }
            m_View.SetMarkCount(m_MarkCount);
        }
    }
}
