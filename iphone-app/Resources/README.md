# Resources

## Purpose
Files bundled into both app targets that aren't Swift code or asset-catalog images.

## Contents map
| File | What it is |
|------|------------|
| `housing.obj` | Band housing display mesh (40k triangles, mm, centred; Y is the thin axis). The repo's only copy (the CAD source is kept outside the repo); also read by `../../host`. Loaded by `Sources/Housing.swift`. |

## Current state
Active. Copied 2026-12-02.

## Update rules
When the CAD mesh changes, copy the new `housing.obj` here under the same name, then
run `xcodegen generate`. `project.yml` adds this folder to the Copy Bundle Resources
phase and leaves this README out.

## Open items (unresolved)
- None for the files themselves. How the IMU sits in the housing is still unmeasured
  (see the app README, "3D model").
