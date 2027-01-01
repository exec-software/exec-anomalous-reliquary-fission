# 0046 · Integrate the separate Linux console

Accepted for the hosted Linux desktop on 2027-01-01.

## Problem

Capturing and releasing a relative mouse interrupts movement between the
desktop and the guest. CPU virtualization alone does little for 3D drawing.
Some guests still need a legacy mouse and display.

## Decision

Give the separate GTK window an xHCI USB tablet by default. Disable automatic
keyboard grabbing on hover. Keep PS/2 for early boot and allow a relative-only
launch. Offer OpenGL and one VirGL adapter as an explicit pair on any of the
three boot profiles. Keep the existing video devices for ordinary launches.
Preserve the sandbox, network isolation and saved disk close guard.

## Tradeoffs

Free movement begins when a guest driver selects the tablet. The desk's
relative trackpad still requires one relative mouse. Use the relative option
for that workflow. VirGL needs compatible host graphics and guest drivers,
and can use software rendering. The GPU choice increases the guest's access
to the host graphics stack. It is separate from KVM and lasts for one boot.
With some VirGL displays QEMU cannot read back a frame. Refuse that
capture and keep interactive control. Losing monitor synchronization
still ends the session. A requested verification capture remains mandatory.

## Verification

Run the media tests across ISO, raw and qcow2 profiles. On a private
display, boot a Linux guest with a USB HID driver. Move over the window
without a click, check absolute coordinates in the guest, then leave it.
For hardware acceleration check the guest renderer and host render device
independently.
