// motors.h - the two drive motors on the TA6586 driver board (ZK-5AD)
#pragma once

void motors_init(void);                    // starts coasting (all inputs low)
void motors_set(float left, float right);  // duty -1..+1 per wheel, + = forward, 0 = brake
void motors_brake(void);                   // both inputs high on both motors: wheels held
void motors_coast(void);                   // all inputs low: wheels spin freely
