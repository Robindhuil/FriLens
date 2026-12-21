using System;
using UnityEngine.UIElements;

namespace FriLens
{
    public enum HudMode
    {
        /// <summary>Availability check still running.</summary>
        Checking,

        /// <summary>AR session live; the numbers mean something.</summary>
        Ar,

        /// <summary>Overlay drawn without AR. Nothing on screen measures anything.</summary>
        Preview
    }

    public enum HudRow { Tracking, Marker, Alignment, FromMarker, Device }

    public enum ValueState { Ok, Warn, Bad, Idle }

    /// <summary>
    /// The only class that touches the HUD's visual tree.
    ///
    /// It never measures and never creates elements — it sets text and flips classes on a
    /// hierarchy that already exists in the UXML. Colours are not set from here either: each
    /// state is a class and the actual values live in the USS, so a repaint is one file rather
    /// than a hunt through code.
    ///
    /// The split matters because the measuring side runs several times a second. Keeping the
    /// view dumb means a change to how something looks cannot break what it reports.
    /// </summary>
    public sealed class DiagnosticsHudView
    {
        const int RowCount = 5;

        /// <summary>Values longer than this wrap to two lines at a smaller size.</summary>
        const int LongValueLength = 18;

        readonly VisualElement m_Root;
        readonly VisualElement m_Hazard;
        readonly VisualElement m_PillDot;
        readonly Label m_PillText;
        readonly Label m_ModeTitle;
        readonly Label m_ModeReason;

        readonly Label[] m_Values = new Label[RowCount];
        readonly Label[] m_Labels = new Label[RowCount];
        readonly VisualElement[] m_Icons = new VisualElement[RowCount];
        readonly VisualElement[] m_Dots = new VisualElement[RowCount];

        readonly Label m_Walked;
        readonly Label m_WalkedNote;
        readonly VisualElement m_WalkedBand;
        readonly Label m_Footer;
        readonly Label m_EyeValue;

        readonly Button m_Reanchor;
        readonly Label m_ReanchorNote;
        readonly Button m_Overlay;
        readonly Label m_OverlayText;
        readonly VisualElement m_OverlayGlyph;
        readonly Button m_Mark;
        readonly Label m_MarkText;
        readonly Button m_Drop;
        readonly Button m_CompactToggle;
        Button m_Ceiling;
        Button m_Target;
        readonly Button m_Record;
        readonly Button m_Map;

        /// <summary>Stlačené tlačidlo nahrávania relácie ARCore.</summary>
        public event Action RecordToggled;

        /// <summary>Stlačené tlačidlo mapovacieho režimu.</summary>
        public event Action MapToggled;

        public event Action Reanchor;
        public event Action Mark;

        /// <summary>Raised when the floor-probe button is pressed.</summary>
        public event Action Drop;

        /// <summary>Raised with the change in assumed eye height, in metres.</summary>
        public event Action<float> EyeHeightAdjusted;

        /// <summary>Raised with whether the ceiling should be drawn.</summary>
        public event Action<bool> CeilingToggled;

        /// <summary>Raised when the marker the alignment must use is stepped on.</summary>
        public event Action TargetCycled;

        bool m_CeilingVisible;

        /// <summary>
        /// Whether the readings are collapsed out of the way of the camera image.
        ///
        /// Not persisted anywhere. A test run is short, and a panel that remembered being
        /// hidden would eventually have somebody staring at a camera feed wondering why no
        /// numbers appear.
        /// </summary>
        public bool IsCompact { get; private set; }

        /// <summary>Raised with the overlay's new visibility.</summary>
        public event Action<bool> OverlayToggled;

        public bool OverlayVisible { get; private set; } = true;

        public DiagnosticsHudView(VisualElement documentRoot)
        {
            m_Root = documentRoot.Q("hud-root")
                ?? throw new ArgumentException("No element named 'hud-root' in the document.",
                    nameof(documentRoot));

            m_Hazard = m_Root.Q("banner-hazard");
            m_PillDot = m_Root.Q("mode-dot");
            m_PillText = m_Root.Q<Label>("mode-pill-text");
            m_ModeTitle = m_Root.Q<Label>("mode-title");
            m_ModeReason = m_Root.Q<Label>("mode-reason");

            BindRow(HudRow.Tracking, "tracking");
            BindRow(HudRow.Marker, "marker");
            BindRow(HudRow.Alignment, "alignment");
            BindRow(HudRow.FromMarker, "from-marker");
            BindRow(HudRow.Device, "device");

            m_Walked = m_Root.Q<Label>("value-walked");
            m_WalkedNote = m_Root.Q<Label>("walked-note");
            m_WalkedBand = m_Root.Q("walked-band");
            m_Footer = m_Root.Q<Label>("footer");
            m_EyeValue = m_Root.Q<Label>("eye-value");

            m_Reanchor = m_Root.Q<Button>("btn-reanchor");
            m_ReanchorNote = m_Root.Q<Label>("btn-reanchor-note");
            m_Overlay = m_Root.Q<Button>("btn-overlay");
            m_OverlayText = m_Root.Q<Label>("btn-overlay-text");
            m_OverlayGlyph = m_Root.Q("btn-overlay-glyph");
            m_Mark = m_Root.Q<Button>("btn-mark");
            m_MarkText = m_Root.Q<Label>("btn-mark-text");
            m_Drop = m_Root.Q<Button>("btn-drop");
            m_CompactToggle = m_Root.Q<Button>("btn-compact");

            m_Reanchor.clicked += () => Reanchor?.Invoke();
            m_Mark.clicked += () => Mark?.Invoke();
            m_Drop.clicked += () => Drop?.Invoke();
            m_Overlay.clicked += ToggleOverlay;
            m_CompactToggle.clicked += () => SetCompact(!IsCompact);

            // A centimetre a press. Coarser would overshoot the thing being tuned; finer would
            // mean standing in a corridor pressing a button forty times.
            m_Root.Q<Button>("btn-eye-down").clicked += () => EyeHeightAdjusted?.Invoke(-0.01f);
            m_Root.Q<Button>("btn-eye-up").clicked += () => EyeHeightAdjusted?.Invoke(0.01f);

            m_Target = m_Root.Q<Button>("btn-target");
            m_Target.clicked += () => TargetCycled?.Invoke();

            m_Record = m_Root.Q<Button>("btn-rec");
            m_Record.clicked += () => RecordToggled?.Invoke();

            m_Map = m_Root.Q<Button>("btn-map");
            m_Map.clicked += () => MapToggled?.Invoke();

            m_Ceiling = m_Root.Q<Button>("btn-ceiling");
            m_Ceiling.clicked += () =>
            {
                SetCeilingVisible(!m_CeilingVisible);
                CeilingToggled?.Invoke(m_CeilingVisible);
            };
        }

        void BindRow(HudRow row, string key)
        {
            var i = (int)row;
            m_Values[i] = m_Root.Q<Label>("value-" + key);
            m_Labels[i] = m_Root.Q<Label>("label-" + key);
            m_Icons[i] = m_Root.Q("icon-" + key);
            m_Dots[i] = m_Root.Q("dot-" + key);
        }

        /// <summary>
        /// Switches the whole HUD to a mode. Preview is deliberately one call that rewrites
        /// everything — banner, rows, headline number, footer and the re-anchor button — so
        /// there is no way to end up half in preview and looking like AR.
        /// </summary>
        public void SetMode(HudMode mode, string reason)
        {
            m_Root.EnableInClassList("hud--preview", mode == HudMode.Preview);
            m_Hazard.EnableInClassList("is-hidden", mode != HudMode.Preview);
            m_ModeReason.text = reason;

            switch (mode)
            {
                case HudMode.Checking:
                    m_ModeTitle.text = "CHECKING";
                    m_PillText.text = "CHECKING";
                    SetPillTone("idle");
                    break;

                case HudMode.Ar:
                    m_ModeTitle.text = "AR";
                    m_PillText.text = "MEASURING";
                    SetPillTone("ok");
                    break;

                case HudMode.Preview:
                    m_ModeTitle.text = "PREVIEW — NOT A TEST";
                    m_PillText.text = "MEASURING NOTHING";
                    SetPillTone("accent");

                    SetRow(HudRow.Tracking, "unavailable", ValueState.Idle);
                    SetRow(HudRow.Marker, "not seen", ValueState.Idle);
                    SetRow(HudRow.Alignment, "not measuring", ValueState.Idle);
                    SetRow(HudRow.FromMarker, "—", ValueState.Idle);
                    SetWalkedText("not measuring", ValueState.Idle);
                    SetWalkedNote("");
                    break;
            }
        }

        void SetPillTone(string tone)
        {
            m_PillDot.EnableInClassList("pill-dot--idle", tone == "idle");
            m_PillDot.EnableInClassList("pill-dot--ok", tone == "ok");
            m_PillDot.EnableInClassList("pill-dot--accent", tone == "accent");
        }

        /// <summary>
        /// Enables the re-anchor button, or disables it and says why.
        ///
        /// The reason matters more than the disabling. With an empty reference image library the
        /// button used to look ready, collect nothing, and time out — which reads as a broken
        /// alignment rather than as a missing marker.
        /// </summary>
        public void SetReanchorAvailable(bool available, string reason = "")
        {
            m_Reanchor.SetEnabled(available);
            m_ReanchorNote.EnableInClassList("is-hidden", available);

            if (!available && reason.Length > 0)
                m_ReanchorNote.text = reason;
        }

        /// <summary>
        /// Renames a row. Used where the honest name depends on the state — "From marker" means
        /// nothing until a marker has been aligned to, and until then the distance is measured
        /// from wherever counting happened to start.
        /// </summary>
        public void SetRowLabel(HudRow row, string text)
        {
            var label = m_Labels[(int)row];
            if (label != null)
                label.text = text;
        }

        public void SetRow(HudRow row, string text, ValueState state)
        {
            var i = (int)row;

            var value = m_Values[i];
            value.text = text;
            value.EnableInClassList("v--long", text.Length > LongValueLength);
            ApplyState(value, state);

            // The icon frame carries the state as well as the value, so the row reads at a
            // glance from the shape and colour of the frame without parsing the text.
            var icon = m_Icons[i];
            icon.EnableInClassList("row-icon--active", state == ValueState.Ok);
            icon.EnableInClassList("row-icon--warn", state == ValueState.Warn);
            icon.EnableInClassList("row-icon--bad", state == ValueState.Bad);

            m_Dots[i].EnableInClassList("is-hidden", state != ValueState.Ok);
        }

        public void SetWalked(float meters, ValueState state)
        {
            SetWalkedText(meters.ToString("0.0") + " m", state);
        }

        /// <summary>
        /// Second line under the headline figure. An empty string hides it, so a caller with
        /// nothing to add does not have to leave a blank line behind.
        /// </summary>
        public void SetWalkedNote(string text)
        {
            m_WalkedNote.text = text;
            m_WalkedNote.EnableInClassList("is-hidden", string.IsNullOrEmpty(text));
        }

        void SetWalkedText(string text, ValueState state)
        {
            m_Walked.text = text;
            ApplyState(m_Walked, state);

            // The accent band under the number lights only while the figure is trustworthy.
            m_WalkedBand.EnableInClassList("is-hidden", state != ValueState.Ok);
        }

        static void ApplyState(Label label, ValueState state)
        {
            label.EnableInClassList("v--ok", state == ValueState.Ok);
            label.EnableInClassList("v--warn", state == ValueState.Warn);
            label.EnableInClassList("v--bad", state == ValueState.Bad);
            label.EnableInClassList("v--idle", state == ValueState.Idle);
        }

        /// <summary>
        /// Collapses the readings to a single line, or brings them back.
        ///
        /// One class on the root does the whole thing; the USS decides what survives. Hiding
        /// elements one by one from here would put the decision in two files and guarantee they
        /// disagree the first time a row is added.
        /// </summary>
        public void SetCompact(bool compact)
        {
            IsCompact = compact;
            m_Root.EnableInClassList("hud--compact", compact);
            m_CompactToggle.text = compact ? "full" : "compact";
        }

        /// <summary>
        /// Marks the readings as not to be trusted.
        ///
        /// Do 0.3.1 compact skrýval riadok zarovnania a táto trieda ho vracala. Od 0.3.2 ho
        /// compact ukazuje vždy, takže trieda už len nesie stav pre štýl.
        /// </summary>
        public void SetAlert(bool alert)
        {
            m_Root.EnableInClassList("hud--alert", alert);
        }

        void ToggleOverlay()
        {
            SetOverlayVisible(!OverlayVisible);
            OverlayToggled?.Invoke(OverlayVisible);
        }

        /// <summary>Sets the button's appearance without raising <see cref="OverlayToggled"/>.</summary>
        public void SetOverlayVisible(bool visible)
        {
            OverlayVisible = visible;
            m_OverlayText.text = visible ? "Hide overlay" : "Show overlay";
            m_OverlayGlyph.EnableInClassList("glyph--overlay-hide", visible);
            m_OverlayGlyph.EnableInClassList("glyph--overlay-show", !visible);
        }

        /// <summary>
        /// Sets the ceiling button's appearance without raising <see cref="CeilingToggled"/>.
        /// </summary>
        public void SetCeilingVisible(bool visible)
        {
            m_CeilingVisible = visible;
            m_Ceiling.EnableInClassList("btn-step--on", visible);
        }

        /// <summary>
        /// Shows which marker an alignment is allowed to come from.
        ///
        /// Highlighted while it is restricted to one, because "any" is the state in which a
        /// reading cannot be attributed to a marker, and that has to be visible without reading
        /// the word.
        /// </summary>
        public void SetTargetLabel(string text, bool restricted)
        {
            m_Target.text = text;
            m_Target.EnableInClassList("btn-step--on", restricted);
        }

        /// <summary>Či beží nahrávanie relácie. Zvýraznené, aby sa nedalo zabudnúť zapnuté.</summary>
        public void SetRecording(bool recording)
        {
            m_Record.text = recording ? "REC" : "rec";
            m_Record.EnableInClassList("btn-step--on", recording);
        }

        /// <summary>Či beží mapovací prechod a koľko snímok je uložených.</summary>
        public void SetMapping(bool mapping, int saved)
        {
            m_Map.text = mapping ? $"MAP {saved}" : "map";
            m_Map.EnableInClassList("btn--on", mapping);
        }

        /// <summary>Číslo posledného Mark, aby sa dalo zapísať do hárku bez počítania.</summary>
        public void SetMarkCount(int marks)
        {
            m_MarkText.text = marks == 0 ? "Mark" : $"Mark {marks}";
        }

        /// <summary>Shows the assumed height of the camera above the floor.</summary>
        public void SetEyeHeight(float meters)
        {
            m_EyeValue.text = meters.ToString("0.00") + " m";
        }

        public void SetLog(string fileName, int rows, int marks)
        {
            m_Footer.RemoveFromClassList("footer--alert");
            m_Footer.text = $"log: {fileName} · {rows} rows · {marks} marks";
        }

        public void SetLogNotWriting()
        {
            m_Footer.AddToClassList("footer--alert");
            m_Footer.text = "log: not writing";
        }
    }
}
