import { useRef, useState, useMemo, useCallback } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Html } from '@react-three/drei';
import * as THREE from 'three';
import { computeLandDotPositions, latLonToVector3 } from './globeGeometry';

// Momentum projection after a drag release -- same exponential-decay form
// real scroll/flick deceleration uses (not the physics-textbook v^2/(2*decel)
// form), so a flick feels like it throws the globe rather than just stopping.
const DECELERATION = 0.94; // per-frame angular-velocity decay while coasting
const AUTO_ROTATE_SPEED = 0.012; // rad/frame when idle
const DRAG_HYSTERESIS_PX = 8; // below this, a pointer gesture is a tap, not a drag

function GlobeDots() {
  const positions = useMemo(() => computeLandDotPositions(), []);
  return (
    <points>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial
        color="#ff90e8"
        size={0.012}
        sizeAttenuation
        transparent
        opacity={0.85}
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </points>
  );
}

function GlobeMarker({ marker, onSelect, isActive }) {
  const [hovered, setHovered] = useState(false);
  const position = useMemo(() => latLonToVector3(marker.lat, marker.lon, 1.01), [marker.lat, marker.lon]);
  return (
    <mesh
      position={position}
      onClick={(e) => { e.stopPropagation(); onSelect(marker); }}
      onPointerOver={(e) => { e.stopPropagation(); setHovered(true); }}
      onPointerOut={() => setHovered(false)}
    >
      <sphereGeometry args={[hovered || isActive ? 0.022 : 0.016, 12, 12]} />
      <meshBasicMaterial color={isActive ? '#3ddc84' : '#ff90e8'} />
      {hovered && (
        <Html center distanceFactor={3.2} zIndexRange={[50, 0]} style={{ pointerEvents: 'none' }}>
          <div className="globe-tooltip">
            <div className="globe-tooltip-place">{marker.place}</div>
            <div className="globe-tooltip-note">{marker.note}</div>
          </div>
        </Html>
      )}
    </mesh>
  );
}

function SpinGroup({ markers, activeMarker, onSelectMarker }) {
  const groupRef = useRef();
  const { gl } = useThree();
  const dragState = useRef({ dragging: false, lastX: 0, lastY: 0, moved: 0, velocityY: 0 });
  const [coasting, setCoasting] = useState(false);
  const [hovering, setHovering] = useState(false);

  const onPointerDown = useCallback((e) => {
    dragState.current = { dragging: true, lastX: e.clientX, lastY: e.clientY, moved: 0, velocityY: 0 };
    setCoasting(false);
    gl.domElement.setPointerCapture?.(e.pointerId);
  }, [gl]);

  const onPointerMove = useCallback((e) => {
    const ds = dragState.current;
    if (!ds.dragging || !groupRef.current) return;
    const dx = e.clientX - ds.lastX;
    const dy = e.clientY - ds.lastY;
    ds.moved += Math.abs(dx) + Math.abs(dy);
    if (ds.moved > DRAG_HYSTERESIS_PX) {
      groupRef.current.rotation.y += dx * 0.005;
      groupRef.current.rotation.x = THREE.MathUtils.clamp(groupRef.current.rotation.x + dy * 0.005, -1.1, 1.1);
      ds.velocityY = dx * 0.005;
    }
    ds.lastX = e.clientX;
    ds.lastY = e.clientY;
  }, []);

  const onPointerUp = useCallback(() => {
    const ds = dragState.current;
    ds.dragging = false;
    if (Math.abs(ds.velocityY) > 0.0005) setCoasting(true);
  }, []);

  useFrame(() => {
    if (!groupRef.current) return;
    const ds = dragState.current;
    if (ds.dragging) return;
    if (coasting) {
      groupRef.current.rotation.y += ds.velocityY;
      ds.velocityY *= DECELERATION;
      if (Math.abs(ds.velocityY) < 0.0003) setCoasting(false);
    } else if (!hovering) {
      // Auto-rotate only when idle and not hovered -- hovering pauses it so
      // a marker tooltip/label doesn't drift out from under the cursor.
      groupRef.current.rotation.y += AUTO_ROTATE_SPEED;
    }
  });

  return (
    <group
      ref={groupRef}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerLeave={(e) => { onPointerUp(e); setHovering(false); }}
      onPointerOver={() => setHovering(true)}
    >
      {/* Invisible hit-test sphere, slightly SMALLER than the dot cloud's own
          radius (1.0) and the markers' (1.01) -- sits behind both, so it only
          catches rays that miss a marker, giving pointer-over a continuous
          surface for "hovering the globe" without blocking marker raycasting
          (a larger hit-sphere would sit in front of the markers and shadow
          them from the ray entirely). */}
      <mesh>
        <sphereGeometry args={[0.97, 24, 24]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>
      <GlobeDots />
      {markers.map((m) => (
        <GlobeMarker key={m.id} marker={m} isActive={activeMarker?.id === m.id} onSelect={onSelectMarker} />
      ))}
    </group>
  );
}

function InteractiveGlobe({ markers = [], onSelectMarker, activeMarker }) {
  return (
    <Canvas
      camera={{ position: [0, 0, 2.6], fov: 45 }}
      style={{ touchAction: 'none', cursor: 'grab', background: 'transparent' }}
      gl={{ alpha: true }}
    >
      <ambientLight intensity={1.2} />
      <SpinGroup markers={markers} activeMarker={activeMarker} onSelectMarker={onSelectMarker} />
    </Canvas>
  );
}

export default InteractiveGlobe;
