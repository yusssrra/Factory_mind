"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { healthColor } from "@/lib/api";

type M = { id: string; name: string; asset_type: string; health: number; forecast: number[]; x: number; y: number; open_alerts: number };
type Layout = { width: number; height: number; zones: { name: string; x: number; y: number; w: number; h: number }[] };

const SHAPES: Record<string, (mat: THREE.Material) => THREE.Object3D> = {
  centrifugal_pump: (m) => { const g = new THREE.Group(); const body = new THREE.Mesh(new THREE.CylinderGeometry(18, 18, 26, 24), m); body.rotation.z = Math.PI / 2; body.position.y = 22; const motor = new THREE.Mesh(new THREE.BoxGeometry(40, 26, 26), m); motor.position.set(-38, 20, 0); g.add(body, motor); return g; },
  induction_motor: (m) => { const c = new THREE.Mesh(new THREE.CylinderGeometry(22, 22, 60, 24), m); c.rotation.z = Math.PI / 2; c.position.y = 24; return c; },
  air_compressor: (m) => { const g = new THREE.Group(); const tank = new THREE.Mesh(new THREE.CylinderGeometry(20, 20, 60, 24), m); tank.position.y = 30; const box = new THREE.Mesh(new THREE.BoxGeometry(46, 30, 40), m); box.position.set(40, 15, 0); g.add(tank, box); return g; },
  cnc_spindle: (m) => { const g = new THREE.Group(); const base = new THREE.Mesh(new THREE.BoxGeometry(70, 20, 50), m); base.position.y = 10; const col = new THREE.Mesh(new THREE.BoxGeometry(20, 70, 20), m); col.position.set(-20, 45, 0); g.add(base, col); return g; },
  conveyor: (m) => { const b = new THREE.Mesh(new THREE.BoxGeometry(120, 10, 30), m); b.position.y = 20; return b; },
};

function label(text: string, color: string) {
  const c = document.createElement("canvas");
  c.width = 256; c.height = 64;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "rgba(13,17,23,.85)"; ctx.fillRect(0, 0, 256, 64);
  ctx.fillStyle = color; ctx.font = "bold 26px sans-serif"; ctx.textAlign = "center"; ctx.fillText(text, 128, 42);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false }));
  s.scale.set(64, 16, 1);
  return s;
}

/** 3D plant floor: machines coloured by health at the selected forecast day. Drag to orbit, scroll to zoom, click to select. */
export default function Twin3D({ layout, machines, day, selected, onSelect }:
  { layout: Layout; machines: M[]; day: number; selected: string; onSelect: (id: string) => void }) {
  const host = useRef<HTMLDivElement>(null);
  const state = useRef<{ update: (day: number, sel: string) => void } | null>(null);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const W = el.clientWidth, H = el.clientHeight;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(W, H);
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#0b0f14");
    const camera = new THREE.PerspectiveCamera(45, W / H, 1, 5000);
    camera.position.set(layout.width / 2, layout.height * 0.9, layout.height * 1.25);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(layout.width / 2, 0, layout.height / 2);
    controls.maxPolarAngle = Math.PI / 2.1;
    controls.update();
    scene.add(new THREE.HemisphereLight(0xffffff, 0x223344, 1.1));
    const sun = new THREE.DirectionalLight(0xffffff, 1.2);
    sun.position.set(300, 600, 400);
    scene.add(sun);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(layout.width, layout.height), new THREE.MeshStandardMaterial({ color: "#111820" }));
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(layout.width / 2, 0, layout.height / 2);
    scene.add(floor);
    for (const z of layout.zones) {
      const zone = new THREE.Mesh(new THREE.PlaneGeometry(z.w, z.h), new THREE.MeshStandardMaterial({ color: "#18222d" }));
      zone.rotation.x = -Math.PI / 2;
      zone.position.set(z.x + z.w / 2, 0.5, z.y + z.h / 2);
      scene.add(zone);
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(z.w, 1, z.h)), new THREE.LineBasicMaterial({ color: "#2a3642" }));
      edges.position.set(z.x + z.w / 2, 1, z.y + z.h / 2);
      scene.add(edges);
      const l = label(z.name, "#8b9bab");
      l.position.set(z.x + 50, 6, z.y + 14);
      l.scale.set(90, 22, 1);
      scene.add(l);
    }
    const objs: { id: string; mat: THREE.MeshStandardMaterial; ring: THREE.Mesh; obj: THREE.Object3D; tag: THREE.Sprite; m: M }[] = [];
    for (const m of machines) {
      const mat = new THREE.MeshStandardMaterial({ color: healthColor(m.health), metalness: 0.3, roughness: 0.6 });
      const obj = (SHAPES[m.asset_type] || ((mm: THREE.Material) => new THREE.Mesh(new THREE.BoxGeometry(40, 40, 40), mm)))(mat);
      obj.position.set(m.x, 0, m.y);
      obj.traverse((o) => { o.userData.id = m.id; });
      scene.add(obj);
      const ring = new THREE.Mesh(new THREE.RingGeometry(52, 58, 48), new THREE.MeshBasicMaterial({ color: "#f5a524", side: THREE.DoubleSide }));
      ring.rotation.x = -Math.PI / 2;
      ring.position.set(m.x, 1.5, m.y);
      scene.add(ring);
      const tag = label(`${m.id} ${m.health.toFixed(0)}%`, healthColor(m.health));
      tag.position.set(m.x, 90, m.y);
      scene.add(tag);
      objs.push({ id: m.id, mat, ring, obj, tag, m });
    }

    const update = (d: number, sel: string) => {
      for (const o of objs) {
        const h = o.m.forecast[Math.min(d, o.m.forecast.length - 1)] ?? o.m.health;
        o.mat.color.set(healthColor(h));
        o.ring.visible = o.id === sel;
        const tag = label(`${o.id} ${h.toFixed(0)}%`, healthColor(h));
        o.tag.material.map?.dispose();
        o.tag.material = tag.material;
      }
    };
    state.current = { update };

    const ray = new THREE.Raycaster();
    const ptr = new THREE.Vector2();
    let down = { x: 0, y: 0 };
    const onDown = (e: PointerEvent) => { down = { x: e.clientX, y: e.clientY }; };
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return; // it was a drag
      const r = renderer.domElement.getBoundingClientRect();
      ptr.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ptr, camera);
      const hit = ray.intersectObjects(objs.map((o) => o.obj), true)[0];
      if (hit?.object.userData.id) onSelect(hit.object.userData.id);
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);
    const onResize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h);
    };
    window.addEventListener("resize", onResize);
    let raf = 0;
    const loop = () => { controls.update(); renderer.render(scene, camera); raf = requestAnimationFrame(loop); };
    loop();
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      controls.dispose();
      renderer.dispose();
      scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose?.(); });
      el.removeChild(renderer.domElement);
      state.current = null;
    };
  }, [layout, machines, onSelect]);

  useEffect(() => { state.current?.update(day, selected); }, [day, selected, machines]);

  return <div ref={host} className="twin3d" role="img" aria-label="3D plant floor. Use the 2D view or the machine list for keyboard access." />;
}
