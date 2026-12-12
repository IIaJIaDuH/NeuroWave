// DJ Franky v2 | motion cues. One unit of time is a quarter note.
#pragma once
#include <algorithm>
#include <cmath>
using std::max;
using std::min;
constexpr float PI = 3.14159265358979323846f, TAU = 2 * PI;
float sat(float x) { return std::clamp(x, 0.f, 1.f); }
float interp(float a, float b, float t) { return a + (b - a) * t; }
float smooth(float a, float b, float x) {
    float t = sat((x - a) / (b - a));
    return t * t * (3 - 2 * t);
}
float sq(float x) { return x * x; }
float bell(float x) { return expf(-x * x); }
float wrap(float x, float m = 24.f) { return x - floorf(x / m) * m; }
struct Pose {
    float b, kick, power, build, breakdown, sweep, charge;
    float yaw, pitch, roll, drop, pan, sway, shoulder, zoom, hair, brace;
    float winkL, winkR, smile, arch, glance, glint, jaw, flash;
    bool analyzed = false;
    float bands[7]{};
};
