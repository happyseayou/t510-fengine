# Export the completed current build from the existing demo-ant project.
# Generated artifacts are deliberately latest-only and are replaced on every export.

set script_dir [file dirname [file normalize [info script]]]
set repo_root [file normalize [file join $script_dir ".."]]
set build_dir [file normalize [file join $repo_root build vivado latest]]
set expected_build_dir [file normalize [file join $repo_root build vivado latest]]
set report_dir [file join $build_dir reports]
set overlay_dir [file join $build_dir overlay]
set metadata_path [file join $repo_root config t510 current_release.json]

proc json_scalar {text key} {
    set pattern [format {"%s"[[:space:]]*:[[:space:]]*("[^"]*"|[-+0-9.eE]+)} $key]
    if {![regexp $pattern $text -> value]} {
        error "current release metadata is missing $key"
    }
    return [string trim $value \" ]
}
if {![file exists $metadata_path]} {
    error "current release metadata not found: $metadata_path"
}
set metadata_fh [open $metadata_path r]
set metadata_json [read $metadata_fh]
close $metadata_fh
foreach key {core_version scaling_profile pfb_output_shift coefficient_fraction_bits fft_shift required_qmc_gain} {
    set release($key) [json_scalar $metadata_json $key]
}

# The published manifest can still describe the preceding hardware while a
# candidate is being built. Never label its new bitstream with that identity.
# Review the completed GUI build and prepare its actual SHA/pending catalog
# before exporting; this guard runs before replacing the previous export.
set candidate_path [file join $repo_root config t510 current_build.json]
if {[file exists $candidate_path]} {
    set candidate_fh [open $candidate_path r]
    set candidate_json [read $candidate_fh]
    close $candidate_fh
    foreach {candidate_key release_key} {
        target_core_version core_version
        spec_header_version spec_header_version
        spec_header_bytes spec_header_bytes
    } {
        if {[json_scalar $candidate_json $candidate_key] ne [json_scalar $metadata_json $release_key]} {
            error "candidate and release identity differ ($release_key); review the completed GUI build and update the actual bitstream SHA and pending qualifications before export"
        }
    }
    foreach key {spec_header_version spec_header_bytes} {
        set release($key) [json_scalar $metadata_json $key]
    }
}

if {[current_project -quiet] eq ""} {
    error "current T510 release export requires the existing demo-ant project to be open"
}
set project_name [get_property NAME [current_project]]
set project_dir [file normalize [get_property DIRECTORY [current_project]]]
if {$project_name ne "demo-ant" || $project_dir ne $repo_root} {
    error "current T510 release export only accepts the current demo-ant project at $repo_root"
}
if {$build_dir ne $expected_build_dir} {
    error "Refusing to replace unexpected build directory: $build_dir"
}

set source_defines [get_property verilog_define [get_filesets sources_1]]
if {[llength $source_defines] != 0} {
    error "current T510 release current RTL must export without build defines; found $source_defines"
}
set synth_status [get_property STATUS [get_runs synth_1]]
set impl_status [get_property STATUS [get_runs impl_1]]
if {![string match "synth_design Complete*" $synth_status]} {
    error "current T510 release synthesis is incomplete: $synth_status"
}
if {![string match "write_bitstream Complete*" $impl_status]} {
    error "current T510 release implementation/bitstream is incomplete: $impl_status"
}

if {[file exists $build_dir]} {
    file delete -force $build_dir
}
file mkdir $overlay_dir $report_dir
open_run impl_1
report_timing_summary -delay_type min_max -report_unconstrained -file [file join $report_dir timing_summary.rpt]
report_route_status -file [file join $report_dir route_status.rpt]
report_bus_skew -warn_on_violation -file [file join $report_dir bus_skew.rpt]
source [file join $repo_root scripts t510_timing_gate_common.tcl]
set skew_handle [open [file join $report_dir bus_skew.rpt] r]
set release_skew [read $skew_handle];close $skew_handle
::t510_timing_gate::parse_bus_skew $release_skew
set binding_report [file join [get_property DIRECTORY [get_runs impl_1]] current_fifo_retirement_binding.rpt]
if {![file exists $binding_report]} {error "current T510 release retirement binding evidence missing"}
file copy -force $binding_report [file join $report_dir fifo_retirement_binding.rpt]
report_drc -file [file join $report_dir drc.rpt]
report_methodology -file [file join $report_dir methodology.rpt]
report_utilization -hierarchical -file [file join $report_dir utilization_hierarchical.rpt]
report_clock_utilization -file [file join $report_dir clock_utilization.rpt]
write_checkpoint -force [file join $report_dir t510_fengine_board_top_routed.dcp]

set setup_paths [get_timing_paths -quiet -delay_type max -max_paths 1 -nworst 1]
set hold_paths [get_timing_paths -quiet -delay_type min -max_paths 1 -nworst 1]
if {[llength $setup_paths] == 0 || [llength $hold_paths] == 0} {
    error "current T510 release timing gate could not obtain setup and hold paths"
}
set wns [get_property SLACK [lindex $setup_paths 0]]
set whs [get_property SLACK [lindex $hold_paths 0]]
if {$wns < 0.0 || $whs < 0.0} {
    error "current T510 release timing failed: WNS=$wns WHS=$whs"
}
foreach violation [get_drc_violations -quiet] {
    set severity [string toupper [get_property SEVERITY $violation]]
    if {$severity eq "ERROR" || $severity eq "CRITICAL WARNING"} {
        error "current T510 release DRC failed: [get_property ID $violation] $severity"
    }
}

set bd_file [get_files -quiet */t510_rfdc_bd.bd]
if {[llength $bd_file] != 1} {
    error "current T510 release export expected one block design, found $bd_file"
}
generate_target all [lindex $bd_file 0]
open_bd_design [lindex $bd_file 0]
validate_bd_design
write_bd_tcl -force [file join $overlay_dir t510_fengine.tcl]

set top_name [get_property TOP [get_filesets sources_1]]
set bit_src [file join [get_property DIRECTORY [get_runs impl_1]] "${top_name}.bit"]
if {![file exists $bit_src]} {
    error "current T510 release bitstream not found at $bit_src"
}
file copy $bit_src [file join $overlay_dir t510_fengine.bit]

set hwh_candidates [get_files -quiet */t510_rfdc_bd.hwh]
if {[llength $hwh_candidates] != 1} {
    error "current T510 release expected one generated HWH, found $hwh_candidates"
}
file copy [lindex $hwh_candidates 0] [file join $overlay_dir t510_fengine.hwh]

set rfdc_xci_candidates [get_files -quiet -all *usp_rf_data_converter*.xci]
if {[llength $rfdc_xci_candidates] != 1} {
    error "current T510 release expected one active RFDC XCI, found $rfdc_xci_candidates"
}
file copy [lindex $rfdc_xci_candidates 0] [file join $overlay_dir t510_fengine_rfdc.xci]

set synth_log [file join [get_property DIRECTORY [get_runs synth_1]] runme.log]
set impl_log [file join [get_property DIRECTORY [get_runs impl_1]] runme.log]
if {[file exists $synth_log]} {
    file copy $synth_log [file join $report_dir synthesis_run.log]
}
if {[file exists $impl_log]} {
    file copy $impl_log [file join $report_dir implementation_run.log]
}

set manifest [file join $overlay_dir t510_fengine.manifest.txt]
set fh [open $manifest w]
puts $fh "release=latest"
puts $fh "core_version=$release(core_version)"
if {[info exists release(spec_header_version)]} {
    puts $fh "spec_header_version=$release(spec_header_version)"
    puts $fh "spec_header_bytes=$release(spec_header_bytes)"
}
puts $fh "scaling_profile=$release(scaling_profile)"
puts $fh "pfb_output_shift=$release(pfb_output_shift)"
puts $fh "coefficient_fraction_bits=$release(coefficient_fraction_bits)"
puts $fh "fft_shift=$release(fft_shift)"
puts $fh "required_qmc_gain=$release(required_qmc_gain)"
puts $fh "project=$project_name"
puts $fh "project_dir=$project_dir"
puts $fh "part=[get_property PART [current_project]]"
puts $fh "top=$top_name"
puts $fh "source_defines=$source_defines"
puts $fh "bit=[file join $overlay_dir t510_fengine.bit]"
puts $fh "hwh=[file join $overlay_dir t510_fengine.hwh]"
puts $fh "bd_tcl=[file join $overlay_dir t510_fengine.tcl]"
puts $fh "rfdc_xci=[file join $overlay_dir t510_fengine_rfdc.xci]"
puts $fh "report_dir=$report_dir"
puts $fh "wns=$wns"
puts $fh "whs=$whs"
close $fh

set summary [file join $report_dir build_summary.txt]
set fh [open $summary w]
puts $fh "release=latest"
puts $fh "core_version=$release(core_version)"
puts $fh "project=$project_name"
puts $fh "project_dir=$project_dir"
puts $fh "part=[get_property PART [current_project]]"
puts $fh "top=$top_name"
puts $fh "synth_status=$synth_status"
puts $fh "impl_status=$impl_status"
puts $fh "wns=$wns"
puts $fh "whs=$whs"
close $fh

puts "T510_CURRENT_PROJECT_EXPORT_PASS build_dir=$build_dir report_dir=$report_dir WNS=$wns WHS=$whs"
