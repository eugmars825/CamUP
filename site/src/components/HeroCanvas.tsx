import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import Ola from "ola";
import { PauseIcon, PlayIcon } from "./Icons";

interface HeroCanvasProps {
  theme: "dark" | "light";
}

export function HeroCanvas({ theme }: HeroCanvasProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [paused, setPaused] = useState(() =>
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
  const [webglFailed, setWebglFailed] = useState(false);
  const pausedRef = useRef(paused);
  const themeRef = useRef(theme);
  pausedRef.current = paused;
  themeRef.current = theme;

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    } catch {
      setWebglFailed(true);
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    const w = wrap.clientWidth || 480;
    const h = wrap.clientHeight || 360;
    renderer.setSize(w, h, false);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(35, w / h, 0.1, 60);
    camera.position.set(0, 1.8, 8.8);
    camera.lookAt(0, 0, 0);

    const ambient = new THREE.AmbientLight(0xffffff, theme === "dark" ? 0.65 : 1.0);
    const key = new THREE.DirectionalLight(0xf6c492, 1.4);
    key.position.set(4, 6, 7);
    const rim = new THREE.DirectionalLight(0xe07a2e, 0.9);
    rim.position.set(-6, -1, 3);
    scene.add(ambient, key, rim);

    const rig = new THREE.Group();
    scene.add(rig);

    // Machined action-camera lens barrel on the left
    const lensGroup = new THREE.Group();
    lensGroup.name = "cameraLens";
    lensGroup.position.set(-2.2, 0, 0);
    const outerRing = new THREE.Mesh(
      new THREE.TorusGeometry(1.15, 0.22, 18, 48),
      new THREE.MeshStandardMaterial({ color: 0x3b352f, metalness: 0.65, roughness: 0.28 })
    );
    const accentRing = new THREE.Mesh(
      new THREE.TorusGeometry(0.88, 0.06, 12, 48),
      new THREE.MeshStandardMaterial({ color: 0xe07a2e, metalness: 0.5, roughness: 0.25 })
    );
    accentRing.position.z = 0.12;
    const glassCore = new THREE.Mesh(
      new THREE.CylinderGeometry(0.76, 0.76, 0.16, 36),
      new THREE.MeshStandardMaterial({ color: 0x45b884, metalness: 0.35, roughness: 0.15, transparent: true, opacity: 0.32 })
    );
    glassCore.rotation.x = Math.PI / 2;
    lensGroup.add(outerRing, accentRing, glassCore);
    rig.add(lensGroup);

    // Three target nodes: Google Drive/rclone, Local NAS, Insta360+ Cloud
    const targets = [
      { name: "nodeCloud", pos: new THREE.Vector3(2.45, 1.15, -0.2), color: 0xe07a2e },
      { name: "nodeNas", pos: new THREE.Vector3(2.55, 0.0, 0.2), color: 0x45b884 },
      { name: "nodeInsta", pos: new THREE.Vector3(2.45, -1.15, -0.1), color: 0xe5a93c },
    ];

    const clipTracks: THREE.KeyframeTrack[] = [];

    targets.forEach((t, idx) => {
      const box = new THREE.Mesh(
        new THREE.BoxGeometry(1.05, 0.62, 0.45),
        new THREE.MeshStandardMaterial({ color: t.color, metalness: 0.35, roughness: 0.32, transparent: true, opacity: 0.34 })
      );
      box.position.copy(t.pos);
      const edge = new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.BoxGeometry(1.08, 0.65, 0.48)),
        new THREE.LineBasicMaterial({ color: t.color, transparent: true, opacity: 0.85 })
      );
      edge.position.copy(t.pos);
      rig.add(box, edge);

      const curve = new THREE.QuadraticBezierCurve3(
        new THREE.Vector3(-1.35, 0, 0.05),
        new THREE.Vector3(0.45, t.pos.y * 0.72, 0.45),
        t.pos.clone().add(new THREE.Vector3(-0.55, 0, 0))
      );
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(curve.getPoints(28)),
        new THREE.LineBasicMaterial({ color: t.color, transparent: true, opacity: 0.5 })
      );
      rig.add(line);

      const packet = new THREE.Mesh(
        new THREE.BoxGeometry(0.24, 0.16, 0.16),
        new THREE.MeshStandardMaterial({ color: t.color, metalness: 0.45, roughness: 0.25 })
      );
      packet.name = `clipPacket${idx}`;
      rig.add(packet);

      const times: number[] = [];
      const values: number[] = [];
      const offset = idx * 0.33;
      for (let i = 0; i <= 16; i++) {
        const u = i / 16;
        const p = curve.getPoint((u + offset) % 1);
        times.push(u * 3.6);
        values.push(p.x, p.y, p.z);
      }
      const vt = new THREE.VectorKeyframeTrack(`clipPacket${idx}.position`, times, values);
      vt.setInterpolation(THREE.InterpolateSmooth);
      clipTracks.push(vt);
    });

    const q0 = new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0.25, 0));
    const q1 = new THREE.Quaternion().setFromEuler(new THREE.Euler(0.08, -0.25, Math.PI * 0.5));
    const q2 = new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0.25, Math.PI));
    const qTrack = new THREE.QuaternionKeyframeTrack(
      "cameraLens.quaternion",
      [0, 1.8, 3.6],
      [q0.x, q0.y, q0.z, q0.w, q1.x, q1.y, q1.z, q1.w, q2.x, q2.y, q2.z, q2.w]
    );
    clipTracks.push(qTrack);

    const mixer = new THREE.AnimationMixer(rig);
    const clip = new THREE.AnimationClip("camup-ingest", 3.6, clipTracks);
    mixer.clipAction(clip).play();
    mixer.update(0.8);

    const pointer = Ola({ x: 0, y: 0 }, 240);
    const onMove = (e: PointerEvent) => {
      const r = wrap.getBoundingClientRect();
      pointer.x = Math.max(-1, Math.min(1, ((e.clientX - r.left) / Math.max(r.width, 1)) * 2 - 1));
      pointer.y = Math.max(-1, Math.min(1, ((e.clientY - r.top) / Math.max(r.height, 1)) * 2 - 1));
    };
    window.addEventListener("pointermove", onMove, { passive: true });

    let inView = true;
    const io = new IntersectionObserver((es) => { inView = es[0]?.isIntersecting ?? true; }, { threshold: 0.05 });
    io.observe(wrap);

    const clock = new THREE.Clock();
    const renderLoop = () => {
      const dt = Math.min(clock.getDelta(), 0.05);
      ambient.intensity = themeRef.current === "dark" ? 0.65 : 1.05;
      if (!pausedRef.current && inView && !document.hidden) {
        mixer.update(dt);
        rig.rotation.y = pointer.x * 0.2;
        rig.rotation.x = pointer.y * -0.1;
      }
      renderer.render(scene, camera);
    };

    renderer.render(scene, camera);
    if (!document.hidden) renderer.setAnimationLoop(renderLoop);

    const onVis = () => {
      if (document.hidden) renderer.setAnimationLoop(null);
      else { clock.getDelta(); renderer.setAnimationLoop(renderLoop); }
    };
    document.addEventListener("visibilitychange", onVis);

    const fitCamera = (cw: number, ch: number) => {
      const aspect = cw / Math.max(ch, 1);
      camera.aspect = aspect;
      const narrow = aspect < 1.35;
      camera.position.z = narrow ? 8.8 * (1.55 / Math.max(aspect, 0.78)) : 8.8;
      camera.position.y = narrow ? 1.15 : 1.8;
      camera.lookAt(narrow ? -0.22 : 0, narrow ? -0.35 : 0, 0);
      camera.updateProjectionMatrix();
      renderer.setSize(cw, ch, false);
    };
    fitCamera(w, h);

    const ro = new ResizeObserver(() => {
      const nw = wrap.clientWidth || 480;
      const nh = wrap.clientHeight || 360;
      fitCamera(nw, nh);
      renderer.render(scene, camera);
    });
    ro.observe(wrap);

    return () => {
      renderer.setAnimationLoop(null);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("pointermove", onMove);
      io.disconnect();
      ro.disconnect();
      mixer.stopAllAction();
      renderer.dispose();
    };
  }, []);

  return (
    <div ref={wrapRef} className="scene-stage viewfinder-frame" aria-label="3D action-camera lens ring routing footage blocks to cloud, NAS, and Insta360+ targets">
      {webglFailed ? (
        <div className="scene-fallback"><p>3D preview unavailable in this browser context.</p></div>
      ) : (
        <canvas ref={canvasRef} className="scene-canvas" />
      )}
      <div className="scene-controls">
        <span className="scene-meta tabular-nums">Fan-out: rclone / NAS / Insta360+</span>
        <button
          type="button"
          className="scene-toggle-btn"
          data-scene-toggle
          aria-pressed={paused}
          onClick={() => setPaused((p) => !p)}
        >
          {paused ? <PlayIcon size={14} /> : <PauseIcon size={14} />}
          <span>{paused ? "Play 3D scene" : "Pause 3D scene"}</span>
        </button>
      </div>
    </div>
  );
}
