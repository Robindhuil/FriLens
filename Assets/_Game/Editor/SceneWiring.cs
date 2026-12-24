using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.XR.ARFoundation;

namespace FriLens.EditorTools
{
    /// <summary>
    /// Adds the components a new feature needs and fills in their references.
    ///
    /// Not glamorous, but the alternative is a list of "drag this onto that" in a document, and
    /// a scene wired by hand from a document is wired differently every time. A missed reference
    /// here is a null field that does nothing on the phone and says nothing about why.
    ///
    /// Safe to run repeatedly: it adds what is missing and re-points what is already there.
    /// </summary>
    public static class SceneWiring
    {
        const string ProbeMaterialPath = "Assets/_Game/Materials/FloorProbe.mat";
        const string MapMaterialPath = "Assets/_Game/Materials/LiveMap.mat";

        [MenuItem("FriLens/Wire Scene")]
        public static void Wire()
        {
            var report = new StringBuilder();

            var hud = Object.FindAnyObjectByType<DiagnosticsHud>(FindObjectsInactive.Include);
            if (hud == null)
            {
                Debug.LogError("FriLens: no DiagnosticsHud in the open scene. Open FriLensTest.");
                return;
            }

            var travel = Object.FindAnyObjectByType<CameraTravel>(FindObjectsInactive.Include);
            var anchors = Object.FindAnyObjectByType<ARAnchorManager>(FindObjectsInactive.Include);
            var arCamera = Object.FindAnyObjectByType<ARCameraManager>(FindObjectsInactive.Include);

            if (travel == null || arCamera == null)
            {
                Debug.LogError("FriLens: scene is missing CameraTravel or the AR camera.");
                return;
            }

            var probe = Object.FindAnyObjectByType<FloorProbe>(FindObjectsInactive.Include);
            if (probe == null)
            {
                probe = Undo.AddComponent<FloorProbe>(travel.gameObject);
                report.AppendLine($"added FloorProbe to {travel.gameObject.name}");
            }

            var material = LoadOrCreateMaterial(ProbeMaterialPath, new Color(0.06f, 0.72f, 0.51f, 1f), report);
            var navCollider = EnsureNavCollider(report);

            Set(probe, "m_Camera", arCamera.transform);
            Set(probe, "m_AnchorManager", anchors);
            Set(probe, "m_Material", material);
            Set(probe, "m_NavCollider", navCollider);
            Set(hud, "m_FloorProbe", probe);

            // The log reads these directly rather than through the HUD, so it keeps recording
            // them even if the HUD fails to build.
            var logger = Object.FindAnyObjectByType<SessionLogger>(FindObjectsInactive.Include);
            // Not the live map's: the log's overlay_anchored is about the building.
            var anchoredRoot = Object.FindObjectsByType<AnchoredRoot>(FindObjectsInactive.Include)
                .FirstOrDefault(root => root.GetComponent<LiveMap>() == null);
            if (logger != null)
            {
                Set(logger, "m_FloorProbe", probe);
                Set(logger, "m_AnchoredRoot", anchoredRoot);
            }

            // A default in the source only reaches components that did not exist yet; one already
            // in the scene keeps whatever was serialised, which is how the first shipped guess of
            // 1.70 m outlived being corrected. It is rewritten here only when it still holds that
            // old guess, so a value somebody has since tuned by hand is left alone.
            var eye = new SerializedObject(probe).FindProperty("m_EyeHeightMeters");
            if (eye != null && Mathf.Approximately(eye.floatValue, 1.70f))
            {
                SetFloat(probe, "m_EyeHeightMeters", 1.25f);
                report.AppendLine("probe height 1.70 -> 1.25 m (measured at the moment of a drop)");
            }

            // Prekryvy, ktoré prepína Hide overlay. Strop medzi nimi zámerne nie je: má vlastné
            // tlačidlo, lebo je jediná časť, ktorá dokáže zakryť celú obrazovku. Doteraz bolo
            // pole prázdne a m_Ceiling null, takže obe tlačidlá menili len svoj vlastný vzhľad.
            SetArray(hud, "m_Overlays", new Object[]
            {
                RendererOf("NavOverlay"),
                RendererOf("WallOverlay"),
            });
            Set(hud, "m_Ceiling", RendererOf("CeilingOverlay"));

            // Zarovnanie potrebuje vedieť o relokalizačných skokoch a o strate trackingu, inak
            // fit môže zmiešať polohy značiek z dvoch rôznych máp.
            var alignment = Object.FindAnyObjectByType<MarkerAlignment>(FindObjectsInactive.Include);
            var continuity = Object.FindAnyObjectByType<TrackingContinuity>(FindObjectsInactive.Include);
            if (alignment != null)
            {
                Set(alignment, "m_Travel", travel);
                Set(alignment, "m_Continuity", continuity);
            }

            // Ukazovateľ dôvery. Visí tam, kde ostatné runtime komponenty.
            var confidence = Object.FindAnyObjectByType<AlignmentConfidence>(FindObjectsInactive.Include);
            if (confidence == null && alignment != null)
            {
                confidence = Undo.AddComponent<AlignmentConfidence>(alignment.gameObject);
                report.AppendLine($"added AlignmentConfidence to {alignment.gameObject.name}");
            }

            if (confidence != null)
            {
                Set(confidence, "m_Alignment", alignment);
                Set(confidence, "m_Travel", travel);
                Set(hud, "m_Confidence", confidence);
            }

            // Mapovací režim (ADR 012): snímky s pózou do telefónu a živý obraz na notebook.
            // Body ARCore potrebuje len monitor; manažér patrí na XR Origin, kde je ARAnchorManager.
            var pointClouds = Object.FindAnyObjectByType<ARPointCloudManager>(FindObjectsInactive.Include);
            if (pointClouds == null && anchors != null)
            {
                pointClouds = Undo.AddComponent<ARPointCloudManager>(anchors.gameObject);
                report.AppendLine($"added ARPointCloudManager to {anchors.gameObject.name}");
            }

            var link = Object.FindAnyObjectByType<MonitorLink>(FindObjectsInactive.Include);
            if (link == null)
            {
                link = Undo.AddComponent<MonitorLink>(travel.gameObject);
                report.AppendLine($"added MonitorLink to {travel.gameObject.name}");
            }
            Set(link, "m_Camera", arCamera.transform);
            Set(link, "m_CameraManager", arCamera);
            Set(link, "m_PointClouds", pointClouds);
            Set(link, "m_Logger", logger);

            var capture = Object.FindAnyObjectByType<MappingCapture>(FindObjectsInactive.Include);
            if (capture == null)
            {
                capture = Undo.AddComponent<MappingCapture>(travel.gameObject);
                report.AppendLine($"added MappingCapture to {travel.gameObject.name}");
            }
            Set(capture, "m_CameraManager", arCamera);
            Set(capture, "m_Camera", arCamera.transform);
            Set(capture, "m_Logger", logger);
            Set(capture, "m_Link", link);
            Set(hud, "m_Capture", capture);
            Set(link, "m_Capture", capture);
            Set(link, "m_Travel", travel);

            // Živá poloha: body mapy z notebooku pod vlastnou kotvou, mimo prekryvu budovy.
            var live = Object.FindAnyObjectByType<LiveMap>(FindObjectsInactive.Include);
            if (live == null)
            {
                var holder = new GameObject("LiveMap", typeof(LiveMap), typeof(AnchoredRoot));
                Undo.RegisterCreatedObjectUndo(holder, "Create LiveMap");
                var points = new GameObject("LiveMapPoints", typeof(MeshFilter), typeof(MeshRenderer));
                Undo.RegisterCreatedObjectUndo(points, "Create LiveMapPoints");
                live = holder.GetComponent<LiveMap>();
                Set(live, "m_Points", points.GetComponent<MeshFilter>());
                report.AppendLine("added LiveMap and LiveMapPoints");
            }
            var mapPoints = (MeshFilter)new SerializedObject(live).FindProperty("m_Points").objectReferenceValue;
            var mapRenderer = mapPoints.GetComponent<MeshRenderer>();
            mapRenderer.sharedMaterial = LoadOrCreateMaterial(MapMaterialPath, new Color(1f, 0.67f, 0.24f, 1f), report);
            mapRenderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            mapRenderer.receiveShadows = false;
            var mapAnchor = live.GetComponent<AnchoredRoot>();
            Set(mapAnchor, "m_AnchorManager", anchors);
            Set(mapAnchor, "m_Root", mapPoints.transform);
            Set(live, "m_Link", link);
            Set(live, "m_Travel", travel);
            Set(live, "m_Logger", logger);
            Set(live, "m_Camera", arCamera.transform);
            Set(live, "m_Anchored", mapAnchor);
            Set(hud, "m_Live", live);

            report.AppendLine("wired: probe(camera, anchors, material, nav collider), "
                + "hud.m_FloorProbe, logger.m_FloorProbe, logger.m_AnchoredRoot, "
                + "hud.m_Overlays, hud.m_Ceiling, hud.m_Confidence, "
                + "alignment(travel, continuity), confidence(alignment, travel), "
                + "link(camera, camera manager, point clouds, logger, capture, travel), "
                + "capture(camera manager, camera, logger, link), hud.m_Capture, "
                + "live(link, travel, logger, camera, anchor, points), hud.m_Live");

            var scene = hud.gameObject.scene;
            EditorSceneManager.MarkSceneDirty(scene);
            EditorSceneManager.SaveScene(scene);
            report.AppendLine("scene saved: " + scene.path);

            Debug.Log(report.ToString());
        }

        /// <summary>
        /// Puts a collider on the navigation overlay so a disc can be dropped onto it.
        ///
        /// Nothing in the app does physics, and this collider is never used for collision — it
        /// exists so one ray a session can ask the model where its floor is. That is why it goes
        /// on quietly here rather than being something to remember in the inspector.
        /// </summary>
        static Collider EnsureNavCollider(StringBuilder report)
        {
            var overlay = GameObject.Find("NavOverlay");
            if (overlay == null)
            {
                report.AppendLine("no NavOverlay in the scene; probes will use the height instead.");
                return null;
            }

            var collider = overlay.GetComponent<MeshCollider>();
            if (collider != null)
                return collider;

            collider = Undo.AddComponent<MeshCollider>(overlay);
            report.AppendLine("added MeshCollider to NavOverlay");
            return collider;
        }

        /// <summary>
        /// The discs need to read as instrument marks, not as scenery — unlit, saturated, and
        /// nothing like the overlay's colour, so a disc and the overlay are never confused for
        /// each other in a photograph taken afterwards. The points of the live map the same.
        /// </summary>
        static Material LoadOrCreateMaterial(string path, Color color, StringBuilder report)
        {
            var existing = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (existing != null)
                return existing;

            var shader = Shader.Find("Universal Render Pipeline/Unlit");
            if (shader == null)
            {
                report.AppendLine($"URP Unlit shader not found; {path} not created.");
                return null;
            }

            var material = new Material(shader);
            material.SetColor("_BaseColor", color);

            AssetDatabase.CreateAsset(material, path);
            AssetDatabase.SaveAssets();
            report.AppendLine("created " + path);
            return material;
        }

        static void SetFloat(Object target, string field, float value)
        {
            var so = new SerializedObject(target);
            var property = so.FindProperty(field);
            if (property == null)
            {
                Debug.LogError($"FriLens: {target.GetType().Name} has no field '{field}'.");
                return;
            }

            property.floatValue = value;
            so.ApplyModifiedProperties();
        }

        static void Set(Object target, string field, Object value)
        {
            var so = new SerializedObject(target);
            var property = so.FindProperty(field);
            if (property == null)
            {
                Debug.LogError($"FriLens: {target.GetType().Name} has no field '{field}'.");
                return;
            }

            property.objectReferenceValue = value;
            so.ApplyModifiedProperties();
        }

        /// <summary>
        /// Pole referencií. Rovnaký postup ako <see cref="Set"/>, len sa najprv nastaví dĺžka —
        /// SerializedProperty inak drží starý počet prvkov a priradenie by ticho vypadlo.
        /// </summary>
        static void SetArray(Object target, string field, Object[] values)
        {
            var so = new SerializedObject(target);
            var property = so.FindProperty(field);
            if (property == null)
            {
                Debug.LogError($"FriLens: {target.GetType().Name} has no field '{field}'.");
                return;
            }

            property.arraySize = values.Length;
            for (int i = 0; i < values.Length; i++)
                property.GetArrayElementAtIndex(i).objectReferenceValue = values[i];

            so.ApplyModifiedProperties();
        }

        static Renderer RendererOf(string objectName)
        {
            var found = GameObject.Find(objectName);
            return found != null ? found.GetComponent<Renderer>() : null;
        }
    }
}
