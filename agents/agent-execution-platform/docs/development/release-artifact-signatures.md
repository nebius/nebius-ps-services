# Local artifact-signature verification

The release-artifact signature component composes the existing release-evidence
owner with bounded verification of release-issued SHA-256 subjects. It captures
the original documents and path mappings, authenticates the release and payload
associations, and verifies the selected P-256 bundles sequentially using one
pinned verifier snapshot. Upstream signature references remain unverified.

The owner limits selected references, individual and aggregate bundle bytes,
child duration and the shared verification deadline. Digest subjects are never
substituted with local digest-named files. Cancellation and process-group cleanup
retain the actual child owner; the manifest facade preserves `_CleanupPending`
and its original retained root unchanged.

Independent review found zero scoped findings. The retained source and ordinary
installed runs pass the same 210 cases, including 70 digest controls and 12
observer controls. The integration checkout additionally passes 132 focused unit
cases. These are overlapping checks, not additive unique coverage.
All 296 recorded child-generation absence observations reconcile; 288 include
owned process-group absence and eight helpers share their parent's group.
The passive observer never waits or reaps. A fixture-only non-reaping wait
synchronizes the exited-child control before the observation under test.

Earlier failed diagnostic and child-synchronization trials remain preserved.
Full outbound-network observation, Linux native execution, elapsed 120-second
qualification and the complete downstream configuration-verification gate remain
unqualified. The observation retains false evidence-authenticity, qualification
and runtime-eligibility fields; successful local signatures cannot enable those
capabilities.
