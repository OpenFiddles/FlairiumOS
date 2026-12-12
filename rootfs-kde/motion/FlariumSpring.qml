// Flarium Motion QML spring: true spring physics (mass/spring/damping),
// interruptible and velocity-preserving -- retarget mid-flight and it
// continues from current position+velocity, never jumps. 120Hz-ready:
// QML animations are vsync-driven; nothing here assumes 60fps.
// Solid OpenFiddles palette only, no blur/translucency.
import QtQuick
SpringAnimation {
    // Apple-like critically-soft spring: slight overshoot, fast settle.
    spring: 3.2
    damping: 0.32
    mass: 1.0
    epsilon: 0.001
}
