# Z-Probe support
#
# Copyright (C) 2017-2024  Kevin O'Connor <kevin@koconnor.net>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
from . import manual_probe, probe

######################################################################
# Pin Probe device implementation helpers
######################################################################


# Helper to implement common probing commands
class PinProbeCommandHelper(probe.ProbeCommandHelper):
    def __init__(self, config, probe, query_endstop=None,
                 can_set_z_offset=True):
        self.printer = config.get_printer()
        self.probe = probe
        self.query_endstop = query_endstop
        self.name = config.get_name()
        self.probe_name = self.name.split()[1]

        gcode = self.printer.lookup_object('gcode')
        # QUERY_PROBE command
        self.last_state = False
        gcode.register_mux_command(
            'QUERY_PIN_PROBE',
            'PROBE',
            self.probe_name,
            self.cmd_QUERY_PROBE,
            desc=self.cmd_QUERY_PROBE_help)
        # PROBE command
        self.last_probe_position = gcode.Coord((0., 0., 0.))
        self.last_z_result = 0.
        gcode.register_mux_command(
            'PROBE_PIN',
            'PROBE',
            self.probe_name,
            self.cmd_PROBE,
            desc=self.cmd_PROBE_help)
        # PROBE_CALIBRATE command
        self.probe_calibrate_info = None
        if can_set_z_offset:
            gcode.register_mux_command(
                'PROBE_PIN_CALIBRATE',
                'PROBE',
                self.probe_name,
                self.cmd_PROBE_CALIBRATE,
                desc=self.cmd_PROBE_CALIBRATE_help)
        # Other commands
        self.printer.load_object(config, 'probe_accuracy')
        gcode.register_mux_command(
            'PROBE_PIN_ACCURACY',
            'PROBE',
            self.probe_name,
            self.cmd_PROBE_ACCURACY,
            desc=self.cmd_PROBE_ACCURACY_help)
        if can_set_z_offset:
            gcode.register_mux_command(
            'Z_OFFSET_APPLY_PROBE_PIN',
            'PROBE',
            self.probe_name,
            self.cmd_Z_OFFSET_APPLY_PROBE,
            desc=self.cmd_Z_OFFSET_APPLY_PROBE_help)


# Support homing via probe using the probe:z_virtual_endstop pseudo-pin
class PinHomingViaProbeHelper(probe.HomingViaProbeHelper):
    def __init__(self, config, position_endstop, query_endstop_cb=None):
        self.printer = config.get_printer()
        self.position_endstop = position_endstop
        self.query_endstop_cb = query_endstop_cb
        self.probe_name = config.get_name().split()[1]
        # Register z_virtual_endstop pin
        self.printer.lookup_object('pins').register_chip(
            f'probe_{self.probe_name}', self
        )


######################################################################
# Tools for utilizing the probe
######################################################################

# Helper code that can probe a series of points and report the
# position at each point.
class PinProbePointsHelper(probe.ProbePointsHelper):
    def __init__(self, config, finalize_callback, default_points=None):
        super().__init__(config, finalize_callback, default_points)
        #self.probe_name = self.name.split()[1]
        self.probe_name = "klicky"

    def start_probe(self, gcmd):
        manual_probe.verify_no_manual_probe(self.printer)
        # Lookup objects
        probe = self.printer.lookup_object(
            f'probe_{self.probe_name}', None
        )
        method = gcmd.get('METHOD', 'automatic').lower()
        def_move_z = self.default_horizontal_move_z
        self.horizontal_move_z = gcmd.get_float('HORIZONTAL_MOVE_Z',
                                                def_move_z)
        if probe is None or method == 'manual':
            # Manual probe
            self.lift_speed = self.speed
            self.probe_offsets = (0., 0., 0.)
            self.manual_results = []
            self._manual_probe_start()
            return
        # Perform automatic probing
        self.lift_speed = probe.get_probe_params(gcmd)['lift_speed']
        self.probe_offsets = probe.get_offsets(gcmd)
        if self.horizontal_move_z < self.probe_offsets[2]:
            raise gcmd.error("horizontal_move_z can't be less than"
                             " probe's z_offset")
        probe_session = probe.start_probe_session(gcmd)
        probe_num = 0
        while 1:
            self._raise_tool(not probe_num)
            if probe_num >= len(self.probe_points):
                results = probe_session.pull_probed_results()
                done = self._invoke_callback(results)
                if done:
                    break
                # Caller wants a "retry" - restart probing
                probe_num = 0
            self._move_next(probe_num)
            probe_session.run_probe(gcmd)
            probe_num += 1
        probe_session.end_probe_session()


# Main external probe interface
class PinProbe:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.probe_offsets = probe.ProbeOffsetsHelper(config)
        self.param_helper = probe.ProbeParameterHelper(config)
        self.mcu_probe = probe.ProbeEndstopWrapper(config, self.probe_offsets,
                                                   self.param_helper)
        self.probe_session = probe.SampleAveragingHelper(
            config, self.param_helper, self.mcu_probe.start_probe_session)
        query_endstop = self.mcu_probe.query_endstop
        self.cmd_helper = PinProbeCommandHelper(config, self, query_endstop)
        PinHomingViaProbeHelper(config, self.probe_offsets.get_offsets()[2],
                                query_endstop)
    def get_probe_params(self, gcmd=None):
        return self.param_helper.get_probe_params(gcmd)
    def get_offsets(self, gcmd=None):
        return self.probe_offsets.get_offsets(gcmd)
    def get_status(self, eventtime):
        return self.cmd_helper.get_status(eventtime)
    def start_probe_session(self, gcmd):
        return self.probe_session.start_probe_session(gcmd)

def load_config_prefix(config):
    pinProbe = PinProbe(config)
    probe_name = config.get_name().split()[1]
    config.get_printer().add_object(f'probe_{probe_name}', pinProbe)
    return pinProbe
