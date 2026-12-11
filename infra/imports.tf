# Adopt the live EIP association created by the 2026-12-11 cutover (made by the
# targeted re-association after the stale instance id failure). Without it the
# plan would create a second association. Remove this block after it has been
# applied once.
import {
  to = module.sync_pipeline[0].aws_eip_association.receiver
  id = "eipassoc-069b608fead234194"
}
