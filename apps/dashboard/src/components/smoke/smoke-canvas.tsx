"use client";
import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useRef, useState } from "react";
import { Vector2, type ShaderMaterial } from "three";

import { fragmentShader, vertexShader } from "./shader";

/** The live smoke. Loaded only on wide screens, with motion allowed and WebGL available. */
export default function SmokeCanvas({ onReady }: { onReady: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(true);

  useEffect(() => {
    // Render only while the hero is on screen; the browser already pauses hidden tabs.
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    if (box.current) observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={box} className="absolute inset-0">
      <Canvas
        dpr={[1, 1.5]}
        flat
        frameloop={visible ? "always" : "never"}
        gl={{ antialias: false, alpha: false, powerPreference: "low-power" }}
        onCreated={onReady}
      >
        <Smoke />
      </Canvas>
    </div>
  );
}

function Smoke() {
  const target = useRef({ x: 0, y: 0, speed: 0 });
  const aim = useRef(new Vector2());
  const material = useRef<ShaderMaterial>(null);
  // Created once; changed only through the material, every frame, never during render.
  const [uniforms] = useState(() => ({
    uTime: { value: 0 },
    uRes: { value: new Vector2(1, 1) },
    uPointer: { value: new Vector2() },
    uSwirl: { value: 0 },
  }));

  useEffect(() => {
    let last = { x: 0, y: 0 };
    const move = (event: PointerEvent) => {
      const x = (event.clientX / window.innerWidth) * 2 - 1;
      const y = -((event.clientY / window.innerHeight) * 2 - 1);
      target.current = { x, y, speed: Math.min(1.5, target.current.speed + Math.hypot(x - last.x, y - last.y) * 6) };
      last = { x, y };
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, []);

  useFrame((state, delta) => {
    const u = material.current?.uniforms;
    if (!u) return;
    const ease = 1 - Math.exp(-delta * 2.5); // damped, frame-rate independent
    u.uTime.value += delta;
    u.uRes.value.set(state.size.width, state.size.height);
    u.uPointer.value.lerp(aim.current.set(target.current.x, target.current.y), ease);
    target.current.speed *= Math.exp(-delta * 1.5);
    u.uSwirl.value += (target.current.speed - u.uSwirl.value) * ease;
  });

  return (
    <mesh frustumCulled={false}>
      <planeGeometry args={[2, 2]} />
      <shaderMaterial
        ref={material}
        vertexShader={vertexShader}
        fragmentShader={fragmentShader}
        uniforms={uniforms}
        depthWrite={false}
      />
    </mesh>
  );
}
