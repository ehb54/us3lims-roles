<?php

{};

/*
 * lims_census.php
 *
 * Read-only census of the UltraScan LIMS instance databases on one host.
 *
 * It counts experiments, datasets, cell-channels, edits, models, analysis
 * methods, optics, multi-wavelength channels, run conditions, HPC jobs,
 * GMP autoflow runs and application classes, per instance database.
 *
 * v2 adds measures of AAV multi-wavelength SV and ABDE work: buoyancy (ABDE) experiments by
 * year and their people, autoflow runs by type, GMP flag and year with first
 * and last month, VEL-MWL species selections, velocity experiments by year
 * and wavelength count, AAV analytes and their extinction profiles, the
 * experiments using them and the models on those experiments, gradient
 * buffers, and MWL species-fit runs (SSF-<runID>). Species-fit runs are
 * synthetic, so they are left out of the class tallies and the sample sheet.
 *
 * v3 adds velocity-typed experiments that look like ABDE (a gradient-forming
 * buffer or analyte, or a density-gradient class on any of their datasets).
 * Users have imported ABDE runs as velocity to work around import bugs
 * (tickets #133 and #413), so buoyancy-typed experiments alone undercount
 * ABDE work. Same rules file as v2.
 *
 * v4 adds GMP reports and e-signatures:
 *   - autoflowGMPReport rows by year of timeCreated. That column is
 *     ON UPDATE CURRENT_TIMESTAMP, so the year is the year of the last change;
 *   - autoflowGMPReportEsign rows by eSignStatusAll and by year of their run, through autoflowHistory or
 *     autoflow on the same ID (the table has no date of its own).
 * v5 also counts autoflowGMPReportEsignHistory the same way. Completed
 * signature sets are moved there from the live table, so v4 counted only
 * the pending ones.
 * No blob or JSON column is read.
 *
 * Read-only by construction:
 *   - the session is set READ ONLY before anything else is run;
 *   - every statement goes through q(), which refuses anything that is
 *     not SELECT or SHOW;
 *   - no blob column (rawData.data, editedData.data, model.xml) is read.
 *
 * Free text (descriptions, labels, comments, runIDs) is read on this host
 * to classify datasets. --census writes counts only. --sample-sheet writes
 * free text for a human reviewer, to a mode-600 file that stays on this host.
 *
 * PHP 7.4 or later. Needs mysqli and the dbutils db_config.php.
 */

$self           = $argv[0];
$census_version = "5";
ini_set( 'memory_limit', '4G' );

$STDERR = fopen( 'php://stderr', 'w' );

## PHP 8.1 made mysqli throw by default; report failures the same way on 7.4 and 8.x.
mysqli_report( MYSQLI_REPORT_OFF );

$default_utils_dir = "/home/us3/lims/database/utils";
$default_rules     = __DIR__ . "/census_rules.json";

$notes = <<<__EOD
usage: $self {action} {options}

Read-only census of the UltraScan LIMS instance databases on this host.
Nothing is written to any database. Free text never leaves this host:
--census writes counts only.

Actions (give exactly one)

--census file.json         write the aggregate census to file.json (refuses to overwrite)
--sample-sheet file.tsv    write a validation sheet for a human reviewer. It holds FREE TEXT:
                           it is created mode 600 and must stay on this host
--score file.tsv           score a reviewed sheet (its truth column filled in);
                           prints aggregate precision and recall only
--list-dbs                 list the instance databases a census would read
--help                     print this information and exit

Options

--utils-dir dir            dbutils directory holding db_config.php (default $default_utils_dir)
--rules file.json          classification rules (default census_rules.json next to this script)
--db name                  read only this database (repeatable)
--db-exclude name          skip this database (repeatable)
--include-demo             also read uslims3_Demo (skipped by default)
--keep-db-names            label per-database results with the database name
                           (default: db001, db002, ... in name order)
--host-label text          host label written into the census (default: this host's name)
--sketch-k n               size of the bottom-k sketch of rawData GUIDs, used to find copies
                           of a database on other hosts (default 128, 0 = none)
--seed n                   sample sheet: random seed (required with --sample-sheet)
--per-class n              sample sheet: datasets per predicted application class (default 25)
--residual n               sample sheet: datasets from each of protein_other and unclassified (default 100)

Environment

USLIMS_CENSUS_SALT         if set, each database also gets name_hash = sha256(salt|name), 16 hex.
                           Use one salt for every host, so same-named databases can be matched.

Run it as the us3 user from any directory, preferably with nice and ionice:
the model table is scanned once per database.


__EOD;

## ---------------------------------------------------------------- helpers

function error_exit( $msg ) {
    global $STDERR;
    fwrite( $STDERR, "$msg\nTerminating due to errors.\n" );
    exit( 1 );
}

function note( $msg ) {
    global $STDERR;
    fwrite( $STDERR, $msg . "\n" );
}

function q( $sql, $unbuffered = false ) {
    global $link;
    if ( !preg_match( '/^\s*(select|show)\b/i', $sql ) ) {
        error_exit( "refusing a statement that is not SELECT or SHOW: " . substr( $sql, 0, 80 ) );
    }
    $res = mysqli_query( $link, $sql, $unbuffered ? MYSQLI_USE_RESULT : MYSQLI_STORE_RESULT );
    if ( $res === false ) {
        error_exit( "query failed: $sql\n" . mysqli_error( $link ) );
    }
    return $res;
}

function q_rows( $sql ) {
    $res  = q( $sql );
    $rows = [];
    while ( $row = mysqli_fetch_assoc( $res ) ) {
        $rows[] = $row;
    }
    mysqli_free_result( $res );
    return $rows;
}

function q_value( $sql ) {
    $res = q( $sql );
    $row = mysqli_fetch_row( $res );
    mysqli_free_result( $res );
    return $row ? $row[ 0 ] : null;
}

function sql_str( $s ) {
    global $link;
    return "'" . mysqli_real_escape_string( $link, $s ) . "'";
}

function db_ident( $db ) {
    if ( !preg_match( '/^uslims3_[A-Za-z0-9_]+$/', $db ) ) {
        error_exit( "unusable database name '$db'" );
    }
    return "`$db`";
}

## Schema of one database, read once per database: table => [ column => true ].
function schema_of( $db ) {
    static $cache = [];
    if ( isset( $cache[ $db ] ) ) {
        return $cache[ $db ];
    }
    $schema = [];
    foreach ( q_rows( "select TABLE_NAME t, COLUMN_NAME c from information_schema.COLUMNS where TABLE_SCHEMA = " . sql_str( $db ) ) as $r ) {
        $schema[ $r[ 't' ] ][ $r[ 'c' ] ] = true;
    }
    return $cache[ $db ] = $schema;
}

function has_t( $schema, $t ) {
    return isset( $schema[ $t ] );
}

function has_c( $schema, $t, $c ) {
    return isset( $schema[ $t ][ $c ] );
}

function inc( &$arr, $key, $by = 1 ) {
    $key = (string)$key;
    if ( !isset( $arr[ $key ] ) ) {
        $arr[ $key ] = 0;
    }
    $arr[ $key ] += $by;
}

function norm_text( $s ) {
    $s = preg_replace( '~[_./\\\\]+~', ' ', (string)$s );
    return trim( preg_replace( '~\s+~', ' ', $s ) );
}

function one_line( $s, $max = 400 ) {
    $s = trim( preg_replace( '~[\t\r\n]+~', ' ', (string)$s ) );
    return strlen( $s ) > $max ? substr( $s, 0, $max ) . '...' : $s;
}

## ---------------------------------------------------------------- rules

function load_rules( $file ) {
    if ( !is_readable( $file ) ) {
        error_exit( "rules file '$file' is not readable" );
    }
    $text  = file_get_contents( $file );
    $rules = json_decode( $text, true );
    if ( !is_array( $rules ) ) {
        error_exit( "rules file '$file' is not valid JSON: " . json_last_error_msg() );
    }
    foreach ( [ 'rules_version', 'classes', 'application_classes', 'mwl_min_wavelengths', 'small_molecule_max_mw', 'dense_buffer_min_density', 'mixture_patterns' ] as $k ) {
        if ( !isset( $rules[ $k ] ) ) {
            error_exit( "rules file '$file' lacks '$k'" );
        }
    }
    $rules[ 'sha256' ] = hash( 'sha256', $text );
    $known = [];
    foreach ( $rules[ 'classes' ] as $i => $c ) {
        foreach ( [ 'id', 'fields', 'patterns' ] as $k ) {
            if ( !isset( $c[ $k ] ) ) {
                error_exit( "rules class #$i lacks '$k'" );
            }
        }
        foreach ( $c[ 'fields' ] as $f ) {
            if ( !in_array( $f, [ 'sample', 'buffer', 'run', 'project' ], true ) ) {
                error_exit( "rules class '{$c['id']}' has unknown field group '$f'" );
            }
        }
        $rules[ 'classes' ][ $i ][ 'regex' ] = compile_alternation( $c[ 'patterns' ], $c[ 'id' ] );
        $known[ $c[ 'id' ] ] = true;
    }
    foreach ( $rules[ 'application_classes' ] as $id ) {
        if ( !isset( $known[ $id ] ) ) {
            error_exit( "application class '$id' is not defined in classes" );
        }
    }
    $rules[ 'mixture_regex' ] = compile_alternation( $rules[ 'mixture_patterns' ], 'mixture_patterns' );
    foreach ( [ 'aav_analyte_regex', 'gradient_regex', 'species_fit_run_prefix' ] as $k ) {
        if ( !isset( $rules[ 'aav_abde' ][ $k ] ) || $rules[ 'aav_abde' ][ $k ] === '' ) {
            error_exit( "rules file '$file' lacks aav_abde.$k" );
        }
    }
    $rules[ 'aav_re' ]  = compile_alternation( [ $rules[ 'aav_abde' ][ 'aav_analyte_regex' ] ], 'aav_abde.aav_analyte_regex' );
    $rules[ 'grad_re' ] = compile_alternation( [ $rules[ 'aav_abde' ][ 'gradient_regex' ] ], 'aav_abde.gradient_regex' );
    return $rules;
}

function compile_alternation( $patterns, $what ) {
    $parts = [];
    foreach ( $patterns as $p ) {
        if ( strpos( $p, '~' ) !== false ) {
            error_exit( "pattern in '$what' contains '~': $p" );
        }
        if ( @preg_match( '~' . $p . '~i', '' ) === false ) {
            error_exit( "pattern in '$what' does not compile: $p" );
        }
        $parts[] = '(?:' . $p . ')';
    }
    return '~' . implode( '|', $parts ) . '~i';
}

## Classes whose patterns match $text, for classes that read field group $group.
function match_classes( $rules, $group, $text, &$cache ) {
    if ( $text === '' ) {
        return [];
    }
    $key = $group . "\x01" . $text;
    if ( isset( $cache[ $key ] ) ) {
        return $cache[ $key ];
    }
    $out = [];
    foreach ( $rules[ 'classes' ] as $c ) {
        if ( in_array( $group, $c[ 'fields' ], true ) && preg_match( $c[ 'regex' ], $text ) ) {
            $out[ $c[ 'id' ] ] = true;
        }
    }
    if ( count( $cache ) < 500000 ) {
        $cache[ $key ] = $out;
    }
    return $out;
}

## ---------------------------------------------------------------- per-database load

function parse_raw_filename( $fn ) {
    $p = explode( '.', (string)$fn );
    $n = count( $p );
    if ( $n >= 6 && strtolower( $p[ $n - 1 ] ) === 'auc' ) {
        return [ 'rtype' => strtoupper( $p[ $n - 5 ] ), 'cell' => $p[ $n - 4 ], 'chan' => $p[ $n - 3 ], 'wl' => $p[ $n - 2 ] ];
    }
    return null;
}

function wavelength_bin( $wl ) {
    if ( !is_numeric( $wl ) ) {
        return 'non-numeric';
    }
    $w = floatval( $wl );
    if ( $w < 240 ) return '<240';
    if ( $w < 270 ) return '240-269';
    if ( $w < 290 ) return '270-289';
    if ( $w < 400 ) return '290-399';
    if ( $w < 600 ) return '400-599';
    if ( $w <= 700 ) return '600-700';
    return '>700';
}

function hours_bin( $h ) {
    if ( $h === null ) return 'unknown';
    if ( $h < 1 ) return '<1h';
    if ( $h < 3 ) return '1-3h';
    if ( $h < 6 ) return '3-6h';
    if ( $h < 12 ) return '6-12h';
    if ( $h < 24 ) return '12-24h';
    if ( $h < 48 ) return '24-48h';
    return '48h+';
}

## Model description: runID.triple.e<edit>_a<date>_<TYPE>_<request>_<iter>.model
## (us_mpi_analysis.cpp); desktop fits use 'local' as the request.
function parse_model_description( $d ) {
    $d = (string)$d;
    if ( substr( $d, -6 ) === '.model' ) {
        $d = substr( $d, 0, -6 );
    }
    $pos = strrpos( $d, '.' );
    $aid = $pos === false ? $d : substr( $d, $pos + 1 );
    if ( !preg_match( '~(?:^|_)((?:2DSA|GA|PCSA|DMGA|CUSTOMGRID|Manual|Global|SuperGlobal|COFS|FE)(?:-[A-Za-z0-9]+)*)_([^_]+)(?:_([^_]*))?$~', $aid, $m ) ) {
        return null;
    }
    $tokens = explode( '-', $m[ 1 ] );
    $family = $tokens[ 0 ];
    if ( in_array( 'CG', $tokens, true ) ) {
        $family .= '-CG';
    }
    if ( in_array( 'MW', $tokens, true ) ) {
        $family .= '-MW';
    }
    $req  = $m[ 2 ];
    $iter = isset( $m[ 3 ] ) ? $m[ 3 ] : '';
    return [
        'family' => $family,
        'source' => ctype_digit( $req ) ? 'hpc' : ( strtolower( $req ) === 'local' ? 'local' : 'other' ),
        'mc'     => in_array( 'MC', $tokens, true ) || strncasecmp( $iter, 'mc', 2 ) === 0,
        'fit_mb' => in_array( 'FM', $tokens, true ) || in_array( 'FB', $tokens, true ),
        'it'     => in_array( 'IT', $tokens, true ),
        'global' => in_array( 'GL', $tokens, true ) || $family === 'Global' || $family === 'SuperGlobal',
    ];
}

/*
 * Load and classify one database. Returns:
 *   'counts'   => aggregate counts for the census
 *   'datasets' => rawDataID => [ classes, sample_level, ... ] (no free text)
 */
function census_db( $db, $rules, $opts ) {
    $D      = db_ident( $db );
    $schema = schema_of( $db );
    foreach ( [ 'experiment', 'rawData', 'solution' ] as $t ) {
        if ( !has_t( $schema, $t ) ) {
            return [ 'counts' => [ 'skipped' => "no $t table" ], 'datasets' => [] ];
        }
    }
    $C = [];
    $cache = [];

    ## -------------------------------------------------- projects (text only, cached)
    $proj_text = [];
    if ( has_t( $schema, 'project' ) ) {
        $cols = array_values( array_filter( [ 'description', 'goals', 'molecules', 'AUC_questions', 'notes' ], function ( $c ) use ( $schema ) { return has_c( $schema, 'project', $c ); } ) );
        $sel  = $cols ? ', ' . implode( ', ', $cols ) : '';
        foreach ( q_rows( "select projectID$sel from $D.project" ) as $r ) {
            $t = [];
            foreach ( $cols as $c ) {
                $t[] = $r[ $c ];
            }
            $proj_text[ $r[ 'projectID' ] ] = norm_text( implode( ' ', $t ) );
        }
        $C[ 'projects' ] = count( $proj_text );
    }

    ## -------------------------------------------------- instruments
    $optima_instr = [];
    if ( has_t( $schema, 'instrument' ) ) {
        $oh = has_c( $schema, 'instrument', 'optimaHost' ) ? ', optimaHost' : '';
        foreach ( q_rows( "select instrumentID, name$oh from $D.instrument" ) as $r ) {
            $optima_instr[ $r[ 'instrumentID' ] ] = ( isset( $r[ 'optimaHost' ] ) && trim( (string)$r[ 'optimaHost' ] ) !== '' ) || stripos( (string)$r[ 'name' ], 'optima' ) !== false;
        }
        $C[ 'instruments' ] = count( $optima_instr );
        $C[ 'instruments_optima' ] = count( array_filter( $optima_instr ) );
    }

    ## -------------------------------------------------- experiments
    $exp = [];
    $ecols = [ 'experimentID', 'projectID', 'runID', 'label', 'comment', 'type', 'runType', 'YEAR(dateBegin) yr', 'runTemp', 'instrumentID' ];
    $ecols = array_values( array_filter( $ecols, function ( $c ) use ( $schema ) {
        $col = preg_replace( '~^YEAR\((\w+)\) yr$~', '$1', $c );
        return has_c( $schema, 'experiment', $col );
    } ) );
    $C[ 'experiments_by_type' ] = [];
    $C[ 'experiments_by_runType' ] = [];
    $C[ 'experiments_by_year' ] = [];
    $C[ 'experiments_by_temp' ] = [];
    $C[ 'experiments_on_optima' ] = 0;
    foreach ( q_rows( "select " . implode( ', ', $ecols ) . " from $D.experiment" ) as $r ) {
        $id = $r[ 'experimentID' ];
        $runid = isset( $r[ 'runID' ] ) ? (string)$r[ 'runID' ] : '';
        $exp[ $id ] = [
            'project' => isset( $r[ 'projectID' ] ) ? $r[ 'projectID' ] : null,
            'type'    => isset( $r[ 'type' ] ) ? (string)$r[ 'type' ] : '',
            'run'     => norm_text( $runid . ' ' . ( isset( $r[ 'label' ] ) ? $r[ 'label' ] : '' ) . ' ' . ( isset( $r[ 'comment' ] ) ? $r[ 'comment' ] : '' ) ),
            'runid'   => $runid,
            'yr'      => isset( $r[ 'yr' ] ) && $r[ 'yr' ] !== null && intval( $r[ 'yr' ] ) > 0 ? (string)$r[ 'yr' ] : 'unknown',
            'ssf'     => strncmp( $runid, $rules[ 'aav_abde' ][ 'species_fit_run_prefix' ], strlen( $rules[ 'aav_abde' ][ 'species_fit_run_prefix' ] ) ) === 0,
        ];
        inc( $C[ 'experiments_by_type' ], isset( $r[ 'type' ] ) && $r[ 'type' ] !== null ? $r[ 'type' ] : 'null' );
        inc( $C[ 'experiments_by_runType' ], isset( $r[ 'runType' ] ) && $r[ 'runType' ] !== null ? $r[ 'runType' ] : 'null' );
        inc( $C[ 'experiments_by_year' ], isset( $r[ 'yr' ] ) && $r[ 'yr' ] !== null ? $r[ 'yr' ] : 'null' );
        if ( isset( $r[ 'runTemp' ] ) && is_numeric( $r[ 'runTemp' ] ) ) {
            inc( $C[ 'experiments_by_temp' ], (string)( 5 * floor( ( floatval( $r[ 'runTemp' ] ) + 2.5 ) / 5 ) ) );
        } else {
            inc( $C[ 'experiments_by_temp' ], 'unknown' );
        }
        if ( isset( $r[ 'instrumentID' ] ) && !empty( $optima_instr[ $r[ 'instrumentID' ] ] ) ) {
            $C[ 'experiments_on_optima' ]++;
        }
    }
    $C[ 'experiments' ] = count( $exp );

    ## -------------------------------------------------- speed steps
    $C[ 'experiments_by_max_speed' ] = [];
    $C[ 'experiments_by_duration' ] = [];
    $C[ 'experiments_multi_speed' ] = 0;
    $exp_speed_bin = [];
    $exp_nsteps = [];
    if ( has_t( $schema, 'speedstep' ) ) {
        $ss = [];
        foreach ( q_rows( "select experimentID, rotorspeed, durationhrs, durationmins from $D.speedstep" ) as $r ) {
            $e = $r[ 'experimentID' ];
            if ( !isset( $ss[ $e ] ) ) {
                $ss[ $e ] = [ 'n' => 0, 'max' => 0, 'h' => 0.0 ];
            }
            $ss[ $e ][ 'n' ]++;
            $ss[ $e ][ 'max' ] = max( $ss[ $e ][ 'max' ], intval( $r[ 'rotorspeed' ] ) );
            $ss[ $e ][ 'h' ] += floatval( $r[ 'durationhrs' ] ) + floatval( $r[ 'durationmins' ] ) / 60.0;
        }
        foreach ( $ss as $e => $s ) {
            $exp_nsteps[ $e ] = $s[ 'n' ];
            $exp_speed_bin[ $e ] = (string)( 5000 * intdiv( $s[ 'max' ], 5000 ) );
            inc( $C[ 'experiments_by_max_speed' ], $exp_speed_bin[ $e ] );
            inc( $C[ 'experiments_by_duration' ], hours_bin( $s[ 'h' ] ) );
            if ( $s[ 'n' ] > 1 ) {
                $C[ 'experiments_multi_speed' ]++;
            }
        }
        $C[ 'experiments_with_speedsteps' ] = count( $ss );
    }

    ## -------------------------------------------------- buoyancy (ABDE) experiments
    $C[ 'buoyancy_experiments_by_year' ] = [];
    foreach ( $exp as $e ) {
        if ( strcasecmp( $e[ 'type' ], 'buoyancy' ) === 0 ) {
            inc( $C[ 'buoyancy_experiments_by_year' ], $e[ 'yr' ] );
        }
    }
    if ( has_t( $schema, 'experimentPerson' ) && has_c( $schema, 'experiment', 'type' ) ) {
        $C[ 'buoyancy_people' ] = intval( q_value( "select count(distinct ep.personID) from $D.experimentPerson ep join $D.experiment e on e.experimentID = ep.experimentID where e.type = 'buoyancy'" ) );
    }

    ## -------------------------------------------------- analytes, buffers, solutions
    $analyte = [];
    $agf = has_c( $schema, 'analyte', 'gradientForming' ) ? ', gradientForming' : '';
    $asp = has_c( $schema, 'analyte', 'spectrum' ) ? ", (spectrum is not null and trim(spectrum) <> '') inline_spec" : ', 0 inline_spec';
    if ( has_t( $schema, 'analyte' ) ) {
        foreach ( q_rows( "select analyteID, type, description, molecularWeight$agf$asp from $D.analyte" ) as $r ) {
            $analyte[ $r[ 'analyteID' ] ] = [
                'type'   => (string)$r[ 'type' ],
                'mw'     => is_numeric( $r[ 'molecularWeight' ] ) ? floatval( $r[ 'molecularWeight' ] ) : 0.0,
                'gf'     => !empty( $r[ 'gradientForming' ] ),
                'text'   => norm_text( $r[ 'description' ] ),
                'inline' => !empty( $r[ 'inline_spec' ] ),
            ];
        }
    }
    ## AAV analytes by the rules' aav_analyte_regex, and whether they have an extinction profile.
    $ext = [];
    if ( has_t( $schema, 'spectrum' ) && has_c( $schema, 'spectrum', 'componentType' ) && has_c( $schema, 'spectrum', 'opticsType' ) ) {
        foreach ( q_rows( "select distinct componentID from $D.spectrum where componentType = 'Analyte' and opticsType = 'Extinction'" ) as $r ) {
            $ext[ $r[ 'componentID' ] ] = true;
        }
    }
    $C[ 'analytes_aav_regex' ] = 0;
    $C[ 'analytes_aav_regex_with_extinction' ] = 0;
    $C[ 'analytes_gradient_forming' ] = 0;
    foreach ( $analyte as $aid => $a ) {
        $analyte[ $aid ][ 'aav' ]  = $a[ 'text' ] !== '' && preg_match( $rules[ 'aav_re' ], $a[ 'text' ] ) === 1;
        $analyte[ $aid ][ 'grad' ] = $a[ 'gf' ] || ( $a[ 'text' ] !== '' && preg_match( $rules[ 'grad_re' ], $a[ 'text' ] ) === 1 );
        if ( $analyte[ $aid ][ 'aav' ] ) {
            $C[ 'analytes_aav_regex' ]++;
            if ( isset( $ext[ $aid ] ) || $a[ 'inline' ] ) {
                $C[ 'analytes_aav_regex_with_extinction' ]++;
            }
        }
        if ( $a[ 'gf' ] ) {
            $C[ 'analytes_gradient_forming' ]++;
        }
    }
    $C[ 'analytes' ] = count( $analyte );
    $C[ 'analytes_by_type' ] = [];
    foreach ( $analyte as $a ) {
        inc( $C[ 'analytes_by_type' ], $a[ 'type' ] === '' ? 'null' : $a[ 'type' ] );
    }
    if ( has_t( $schema, 'spectrum' ) && has_c( $schema, 'spectrum', 'componentType' ) ) {
        $C[ 'components_with_spectrum' ] = [];
        foreach ( q_rows( "select componentType, opticsType, count(distinct componentID) n from $D.spectrum group by componentType, opticsType" ) as $r ) {
            $C[ 'components_with_spectrum' ][ $r[ 'componentType' ] . '/' . $r[ 'opticsType' ] ] = intval( $r[ 'n' ] );
        }
    }

    $buffer = [];
    if ( has_t( $schema, 'buffer' ) ) {
        foreach ( q_rows( "select bufferID, description, density from $D.buffer" ) as $r ) {
            $buffer[ $r[ 'bufferID' ] ] = [ 'text' => norm_text( $r[ 'description' ] ), 'density' => is_numeric( $r[ 'density' ] ) ? floatval( $r[ 'density' ] ) : null, 'gf' => false ];
        }
        if ( has_t( $schema, 'bufferLink' ) && has_t( $schema, 'bufferComponent' ) ) {
            $bgf = has_c( $schema, 'bufferComponent', 'gradientForming' ) ? ', bc.gradientForming' : '';
            foreach ( q_rows( "select bl.bufferID, bc.description$bgf from $D.bufferLink bl join $D.bufferComponent bc on bc.bufferComponentID = bl.bufferComponentID" ) as $r ) {
                if ( isset( $buffer[ $r[ 'bufferID' ] ] ) ) {
                    $buffer[ $r[ 'bufferID' ] ][ 'text' ] .= ' ' . norm_text( $r[ 'description' ] );
                    if ( !empty( $r[ 'gradientForming' ] ) ) {
                        $buffer[ $r[ 'bufferID' ] ][ 'gf' ] = true;
                    }
                }
            }
        }
    }
    $C[ 'buffers' ] = count( $buffer );
    $C[ 'buffers_gradient' ] = 0;
    foreach ( $buffer as $bid => $b ) {
        $buffer[ $bid ][ 'grad' ] = $b[ 'gf' ] || ( $b[ 'text' ] !== '' && preg_match( $rules[ 'grad_re' ], $b[ 'text' ] ) === 1 );
        if ( $buffer[ $bid ][ 'grad' ] ) {
            $C[ 'buffers_gradient' ]++;
        }
    }

    $sol = [];
    foreach ( q_rows( "select solutionID, description" . ( has_c( $schema, 'solution', 'notes' ) ? ', notes' : '' ) . " from $D.solution" ) as $r ) {
        $sol[ $r[ 'solutionID' ] ] = [ 'text' => norm_text( $r[ 'description' ] . ' ' . ( isset( $r[ 'notes' ] ) ? $r[ 'notes' ] : '' ) ), 'analytes' => [], 'buffers' => [] ];
    }
    if ( has_t( $schema, 'solutionAnalyte' ) ) {
        foreach ( q_rows( "select solutionID, analyteID from $D.solutionAnalyte" ) as $r ) {
            if ( isset( $sol[ $r[ 'solutionID' ] ] ) && isset( $analyte[ $r[ 'analyteID' ] ] ) ) {
                $sol[ $r[ 'solutionID' ] ][ 'analytes' ][] = $r[ 'analyteID' ];
            }
        }
    }
    if ( has_t( $schema, 'solutionBuffer' ) ) {
        foreach ( q_rows( "select solutionID, bufferID from $D.solutionBuffer" ) as $r ) {
            if ( isset( $sol[ $r[ 'solutionID' ] ] ) && isset( $buffer[ $r[ 'bufferID' ] ] ) ) {
                $sol[ $r[ 'solutionID' ] ][ 'buffers' ][] = $r[ 'bufferID' ];
            }
        }
    }
    $C[ 'solutions' ] = count( $sol );

    ## Solution-level classification (sample + buffer + structural), cached.
    $sol_cls = [];
    foreach ( $sol as $sid => $s ) {
        $sample_text = $s[ 'text' ];
        $has_protein = false;
        $has_na      = false;
        $mw_all_small = count( $s[ 'analytes' ] ) > 0;
        $gf = false;
        foreach ( $s[ 'analytes' ] as $aid ) {
            $a = $analyte[ $aid ];
            $sample_text .= ' ' . $a[ 'text' ];
            if ( strcasecmp( $a[ 'type' ], 'Protein' ) === 0 ) $has_protein = true;
            if ( strcasecmp( $a[ 'type' ], 'DNA' ) === 0 || strcasecmp( $a[ 'type' ], 'RNA' ) === 0 ) $has_na = true;
            ## Only 'Other' analytes count: a protein or nucleic acid entered in kDa would look small.
            $is_other = $a[ 'type' ] === '' || strcasecmp( $a[ 'type' ], 'Other' ) === 0;
            if ( !( $is_other && $a[ 'mw' ] > 0 && $a[ 'mw' ] < $rules[ 'small_molecule_max_mw' ] ) ) $mw_all_small = false;
            if ( $a[ 'gf' ] ) $gf = true;
        }
        $buffer_text = '';
        $dense = false;
        foreach ( $s[ 'buffers' ] as $bid ) {
            $b = $buffer[ $bid ];
            $buffer_text .= ' ' . $b[ 'text' ];
            if ( $b[ 'density' ] !== null && $b[ 'density' ] >= $rules[ 'dense_buffer_min_density' ] ) $dense = true;
            if ( $b[ 'gf' ] ) $gf = true;
        }
        $cls = match_classes( $rules, 'sample', trim( $sample_text ), $cache ) + match_classes( $rules, 'buffer', trim( $buffer_text ), $cache );
        if ( $mw_all_small ) $cls[ 'small_molecule' ] = true;
        if ( $has_na ) $cls[ 'nucleic_acid' ] = true;
        if ( $gf ) $cls[ 'density_gradient' ] = true;
        $aav_an = false;
        $grad   = false;
        foreach ( $s[ 'analytes' ] as $aid ) {
            if ( $analyte[ $aid ][ 'aav' ] ) $aav_an = true;
            if ( $analyte[ $aid ][ 'grad' ] ) $grad = true;
        }
        foreach ( $s[ 'buffers' ] as $bid ) {
            if ( $buffer[ $bid ][ 'grad' ] ) $grad = true;
        }
        $sol_cls[ $sid ] = [
            'aav_an'    => $aav_an,
            'grad'      => $grad,
            'cls'       => $cls,
            'protein'   => $has_protein,
            'n_analyte' => count( $s[ 'analytes' ] ),
            'mixture'   => count( $s[ 'analytes' ] ) >= 2 || ( $sample_text !== '' && preg_match( $rules[ 'mixture_regex' ], $sample_text ) ),
            'dense'     => $dense,
        ];
    }

    ## Run-level classes, per experiment (run text + project text), cached.
    $exp_cls = [];
    foreach ( $exp as $eid => $e ) {
        $cls = match_classes( $rules, 'run', $e[ 'run' ], $cache );
        if ( $e[ 'project' ] !== null && isset( $proj_text[ $e[ 'project' ] ] ) ) {
            $cls += match_classes( $rules, 'project', $proj_text[ $e[ 'project' ] ], $cache );
        }
        $exp_cls[ $eid ] = $cls;
    }

    ## -------------------------------------------------- raw data (datasets), no blob
    $raw = [];
    $chan_wl = [];
    $exp_aav = [];
    $exp_grad = [];
    $C[ 'ssf_datasets' ] = 0;
    $C[ 'datasets_by_optics' ] = [];
    $C[ 'datasets_by_wavelength' ] = [];
    $sketch = [];
    $guidcol = has_c( $schema, 'rawData', 'rawDataGUID' ) ? 'rawDataGUID' : "''";
    $lc = ( has_c( $schema, 'rawData', 'label' ) ? 'label' : "''" ) . ' label, ' . ( has_c( $schema, 'rawData', 'comment' ) ? 'comment' : "''" ) . ' comment';
    foreach ( q_rows( "select rawDataID, $guidcol guid, experimentID, solutionID, filename, $lc from $D.rawData" ) as $r ) {
        $f  = parse_raw_filename( $r[ 'filename' ] );
        $id = $r[ 'rawDataID' ];
        $cc = $f ? $r[ 'experimentID' ] . '|' . $f[ 'cell' ] . '|' . $f[ 'chan' ] : $r[ 'experimentID' ] . '|?|' . $id;
        $is_ssf = isset( $exp[ $r[ 'experimentID' ] ] ) && $exp[ $r[ 'experimentID' ] ][ 'ssf' ];
        $raw[ $id ] = [
            'exp'  => $r[ 'experimentID' ],
            'sol'  => $r[ 'solutionID' ],
            'cc'   => $cc,
            'opt'  => $f ? $f[ 'rtype' ] : 'unknown',
            'cell' => norm_text( $r[ 'label' ] . ' ' . $r[ 'comment' ] ),
            'ssf'  => $is_ssf,
        ];
        inc( $C[ 'datasets_by_optics' ], $raw[ $id ][ 'opt' ] );
        ## Species-fit runs carry species numbers (001, 002, ...) where a wavelength would be.
        inc( $C[ 'datasets_by_wavelength' ], $is_ssf ? 'species-fit' : ( $f ? wavelength_bin( $f[ 'wl' ] ) : 'unknown' ) );
        if ( $is_ssf ) {
            $C[ 'ssf_datasets' ]++;
        } elseif ( $f && in_array( $f[ 'rtype' ], [ 'RA', 'RI' ], true ) ) {
            $chan_wl[ $cc ][ $f[ 'wl' ] ] = true;
        }
        if ( !$is_ssf && isset( $exp[ $r[ 'experimentID' ] ] ) && isset( $sol_cls[ $r[ 'solutionID' ] ] ) ) {
            if ( $sol_cls[ $r[ 'solutionID' ] ][ 'aav_an' ] ) $exp_aav[ $r[ 'experimentID' ] ] = true;
            if ( $sol_cls[ $r[ 'solutionID' ] ][ 'grad' ] ) $exp_grad[ $r[ 'experimentID' ] ] = true;
        }
        if ( $opts[ 'sketch_k' ] > 0 && $r[ 'guid' ] !== '' ) {
            $sketch[] = hexdec( substr( md5( strtolower( $r[ 'guid' ] ) ), 0, 15 ) );
        }
    }
    $C[ 'datasets' ] = count( $raw );
    $cc_all = [];
    foreach ( $raw as $d ) {
        $cc_all[ $d[ 'cc' ] ] = true;
    }
    $C[ 'cell_channels' ] = count( $cc_all );
    $C[ 'channels_by_wavelength_count' ] = [];
    $mwl_cc = [];
    foreach ( $chan_wl as $cc => $wls ) {
        $n = count( $wls );
        $bin = $n <= 3 ? (string)$n : ( $n < 10 ? '4-9' : ( $n < 50 ? '10-49' : '50+' ) );
        inc( $C[ 'channels_by_wavelength_count' ], $bin );
        if ( $n >= $rules[ 'mwl_min_wavelengths' ] ) {
            $mwl_cc[ $cc ] = $n;
        }
    }
    ## -------------------------------------------------- AAV, gradient and species-fit per-experiment tallies
    $exp_maxwl = [];
    foreach ( $chan_wl as $cc => $wls ) {
        $e = strstr( $cc, '|', true );
        $exp_maxwl[ $e ] = max( isset( $exp_maxwl[ $e ] ) ? $exp_maxwl[ $e ] : 0, count( $wls ) );
    }
    $C[ 'velocity_experiments_by_year_maxwl' ] = [];
    foreach ( $exp as $eid => $e ) {
        if ( $e[ 'ssf' ] || strcasecmp( $e[ 'type' ], 'velocity' ) !== 0 ) {
            continue;
        }
        $n = isset( $exp_maxwl[ $eid ] ) ? $exp_maxwl[ $eid ] : 0;
        $bin = $n == 0 ? 'none' : ( $n <= 3 ? (string)$n : ( $n < 10 ? '4-9' : ( $n < 50 ? '10-49' : '50+' ) ) );
        inc( $C[ 'velocity_experiments_by_year_maxwl' ], $e[ 'yr' ] . '/' . $bin );
    }
    $C[ 'aav_analyte_experiments_by_year_type' ] = [];
    $aav_runids = [];
    foreach ( $exp_aav as $eid => $_ ) {
        inc( $C[ 'aav_analyte_experiments_by_year_type' ], $exp[ $eid ][ 'yr' ] . '/' . ( $exp[ $eid ][ 'type' ] === '' ? 'null' : $exp[ $eid ][ 'type' ] ) );
        $aav_runids[ $exp[ $eid ][ 'runid' ] ] = true;
    }
    $C[ 'gradient_experiments_by_type' ] = [];
    foreach ( $exp_grad as $eid => $_ ) {
        inc( $C[ 'gradient_experiments_by_type' ], $exp[ $eid ][ 'type' ] === '' ? 'null' : $exp[ $eid ][ 'type' ] );
    }
    $C[ 'ssf_experiments' ] = 0;
    $C[ 'ssf_of_aav_experiments' ] = 0;
    $plen = strlen( $rules[ 'aav_abde' ][ 'species_fit_run_prefix' ] );
    foreach ( $exp as $e ) {
        if ( $e[ 'ssf' ] ) {
            $C[ 'ssf_experiments' ]++;
            if ( isset( $aav_runids[ substr( $e[ 'runid' ], $plen ) ] ) ) {
                $C[ 'ssf_of_aav_experiments' ]++;
            }
        }
    }

    if ( $opts[ 'sketch_k' ] > 0 ) {
        sort( $sketch );
        $sketch = array_slice( array_values( array_unique( $sketch ) ), 0, $opts[ 'sketch_k' ] );
    }

    ## -------------------------------------------------- edits and models
    $edit_raw = [];
    if ( has_t( $schema, 'editedData' ) ) {
        foreach ( q_rows( "select editedDataID, rawDataID from $D.editedData where rawDataID is not null" ) as $r ) {
            $edit_raw[ $r[ 'editedDataID' ] ] = $r[ 'rawDataID' ];
        }
    }
    $C[ 'edits' ] = count( $edit_raw );
    $edited = [];
    foreach ( $edit_raw as $rid ) {
        $edited[ $rid ] = true;
    }
    $C[ 'datasets_edited' ] = count( array_intersect_key( $edited, $raw ) );

    $C[ 'models' ] = 0;
    $C[ 'models_by_family' ] = [];
    $C[ 'models_flags' ] = [ 'mc' => 0, 'fit_meniscus_bottom' => 0, 'iterative' => 0, 'global' => 0, 'unparsed' => 0, 'no_edit_link' => 0 ];
    $dsm = [];   ## rawDataID => [ best variance, hpc, mc, families ]
    $C[ 'models_on_aav_analyte_experiments' ] = [];
    $C[ 'models_on_ssf_experiments' ] = [];
    if ( has_t( $schema, 'model' ) ) {
        $mci = has_c( $schema, 'model', 'MCIteration' ) ? 'MCIteration' : '1';
        $res = q( "select editedDataID, description, variance, $mci mci from $D.model", true );
        while ( $r = mysqli_fetch_assoc( $res ) ) {
            $C[ 'models' ]++;
            $p = parse_model_description( $r[ 'description' ] );
            if ( $p === null ) {
                $C[ 'models_flags' ][ 'unparsed' ]++;
                $p = [ 'family' => 'unparsed', 'source' => 'other', 'mc' => false, 'fit_mb' => false, 'it' => false, 'global' => false ];
            }
            if ( intval( $r[ 'mci' ] ) > 1 ) {
                $p[ 'mc' ] = true;
            }
            inc( $C[ 'models_by_family' ], $p[ 'family' ] . '/' . $p[ 'source' ] );
            if ( $p[ 'mc' ] ) $C[ 'models_flags' ][ 'mc' ]++;
            if ( $p[ 'fit_mb' ] ) $C[ 'models_flags' ][ 'fit_meniscus_bottom' ]++;
            if ( $p[ 'it' ] ) $C[ 'models_flags' ][ 'iterative' ]++;
            if ( $p[ 'global' ] ) $C[ 'models_flags' ][ 'global' ]++;
            $eid = $r[ 'editedDataID' ];
            if ( !isset( $edit_raw[ $eid ] ) || !isset( $raw[ $edit_raw[ $eid ] ] ) ) {
                $C[ 'models_flags' ][ 'no_edit_link' ]++;
                continue;
            }
            $rid = $edit_raw[ $eid ];
            $mexp = $raw[ $rid ][ 'exp' ];
            if ( isset( $exp_aav[ $mexp ] ) ) {
                inc( $C[ 'models_on_aav_analyte_experiments' ], $p[ 'family' ] . '/' . $p[ 'source' ] );
            }
            if ( $raw[ $rid ][ 'ssf' ] ) {
                inc( $C[ 'models_on_ssf_experiments' ], $p[ 'family' ] . '/' . $p[ 'source' ] );
            }
            if ( !isset( $dsm[ $rid ] ) ) {
                $dsm[ $rid ] = [ 'var' => null, 'hpc' => false, 'mc' => false, 'fam' => [] ];
            }
            $v = floatval( $r[ 'variance' ] );
            if ( $v > 0 && ( $dsm[ $rid ][ 'var' ] === null || $v < $dsm[ $rid ][ 'var' ] ) ) {
                $dsm[ $rid ][ 'var' ] = $v;
            }
            if ( $p[ 'source' ] === 'hpc' ) $dsm[ $rid ][ 'hpc' ] = true;
            if ( $p[ 'mc' ] ) $dsm[ $rid ][ 'mc' ] = true;
            $dsm[ $rid ][ 'fam' ][ $p[ 'family' ] ] = true;
        }
        mysqli_free_result( $res );
    }
    $C[ 'datasets_with_model' ] = count( $dsm );
    $C[ 'datasets_with_hpc_model' ] = 0;
    $C[ 'datasets_with_mc_model' ] = 0;
    $C[ 'datasets_by_family' ] = [];
    $C[ 'best_rmsd_log10_by_optics' ] = [];
    foreach ( $dsm as $rid => $m ) {
        if ( $m[ 'hpc' ] ) $C[ 'datasets_with_hpc_model' ]++;
        if ( $m[ 'mc' ] ) $C[ 'datasets_with_mc_model' ]++;
        foreach ( $m[ 'fam' ] as $fam => $_ ) {
            inc( $C[ 'datasets_by_family' ], $fam );
        }
        if ( $m[ 'var' ] !== null ) {
            $bin = sprintf( '%.1f', floor( log10( sqrt( $m[ 'var' ] ) ) * 10 ) / 10 );
            if ( !isset( $C[ 'best_rmsd_log10_by_optics' ][ $raw[ $rid ][ 'opt' ] ] ) ) {
                $C[ 'best_rmsd_log10_by_optics' ][ $raw[ $rid ][ 'opt' ] ] = [];
            }
            inc( $C[ 'best_rmsd_log10_by_optics' ][ $raw[ $rid ][ 'opt' ] ], $bin );
        }
    }
    if ( has_t( $schema, 'noise' ) ) {
        $C[ 'noise_records' ] = intval( q_value( "select count(*) from $D.noise" ) );
    }

    ## -------------------------------------------------- HPC requests and results
    if ( has_t( $schema, 'HPCAnalysisRequest' ) ) {
        $C[ 'hpc_requests_by_method' ] = [];
        foreach ( q_rows( "select method, count(*) n from $D.HPCAnalysisRequest group by method" ) as $r ) {
            $C[ 'hpc_requests_by_method' ][ (string)$r[ 'method' ] ] = intval( $r[ 'n' ] );
        }
        $C[ 'hpc_requests_by_year' ] = [];
        foreach ( q_rows( "select YEAR(submitTime) y, count(*) n from $D.HPCAnalysisRequest group by y" ) as $r ) {
            $C[ 'hpc_requests_by_year' ][ (string)$r[ 'y' ] ] = intval( $r[ 'n' ] );
        }
        $C[ 'hpc_investigators' ] = intval( q_value( "select count(distinct investigatorGUID) from $D.HPCAnalysisRequest" ) );
    }
    if ( has_t( $schema, 'HPCAnalysisResult' ) && has_c( $schema, 'HPCAnalysisResult', 'queueStatus' ) ) {
        $C[ 'hpc_results_by_status' ] = [];
        $C[ 'hpc_cpu_hours' ] = 0.0;
        ## CPUTime is in seconds per core (uslims_usage.php multiplies by the core count the same way).
        $cpu = has_c( $schema, 'HPCAnalysisResult', 'CPUTime' ) && has_c( $schema, 'HPCAnalysisResult', 'CPUCount' ) ? 'sum(CPUTime*CPUCount)/3600.0' : '0';
        foreach ( q_rows( "select queueStatus, count(*) n, $cpu cpuh from $D.HPCAnalysisResult group by queueStatus" ) as $r ) {
            $C[ 'hpc_results_by_status' ][ (string)$r[ 'queueStatus' ] ] = intval( $r[ 'n' ] );
            $C[ 'hpc_cpu_hours' ] += floatval( $r[ 'cpuh' ] );
        }
    }

    ## -------------------------------------------------- GMP / automation
    $C[ 'autoflow_by_type_year' ] = [];   ## live and history together: "expType/gmp=X/year"
    $C[ 'autoflow_first_last' ] = [];     ## "expType/gmp=X" => [ first => YYYY-MM, last => YYYY-MM ]
    foreach ( [ 'autoflow', 'autoflowHistory' ] as $t ) {
        if ( has_t( $schema, $t ) && has_c( $schema, $t, 'expType' ) && has_c( $schema, $t, 'gmpRun' ) ) {
            $C[ $t . '_by_type' ] = [];
            foreach ( q_rows( "select expType, gmpRun, count(*) n from $D.`$t` group by expType, gmpRun" ) as $r ) {
                $C[ $t . '_by_type' ][ $r[ 'expType' ] . '/gmp=' . $r[ 'gmpRun' ] ] = intval( $r[ 'n' ] );
            }
            $dcols = array_values( array_filter( [ 'runStarted', 'created' ], function ( $c ) use ( $schema, $t ) { return has_c( $schema, $t, $c ); } ) );
            $dexpr = $dcols ? 'nullif(' . ( count( $dcols ) > 1 ? 'coalesce(' . implode( ', ', $dcols ) . ')' : $dcols[ 0 ] ) . ', 0)' : 'NULL';
            foreach ( q_rows( "select expType, gmpRun, date_format($dexpr, '%Y') y, date_format(min($dexpr), '%Y-%m') f, date_format(max($dexpr), '%Y-%m') l, count(*) n from $D.`$t` group by expType, gmpRun, y" ) as $r ) {
                $k = $r[ 'expType' ] . '/gmp=' . $r[ 'gmpRun' ];
                inc( $C[ 'autoflow_by_type_year' ], $k . '/' . ( $r[ 'y' ] === null ? 'unknown' : $r[ 'y' ] ), intval( $r[ 'n' ] ) );
                if ( $r[ 'f' ] !== null ) {
                    if ( !isset( $C[ 'autoflow_first_last' ][ $k ] ) ) {
                        $C[ 'autoflow_first_last' ][ $k ] = [ 'first' => $r[ 'f' ], 'last' => $r[ 'l' ] ];
                    } else {
                        $C[ 'autoflow_first_last' ][ $k ][ 'first' ] = min( $C[ 'autoflow_first_last' ][ $k ][ 'first' ], $r[ 'f' ] );
                        $C[ 'autoflow_first_last' ][ $k ][ 'last' ]  = max( $C[ 'autoflow_first_last' ][ $k ][ 'last' ], $r[ 'l' ] );
                    }
                }
            }
        }
    }
    ## v4: GMP reports and e-signature sets.
    if ( has_t( $schema, 'autoflowGMPReport' ) ) {
        $C[ 'gmp_reports_by_year' ] = [];
        $tc = has_c( $schema, 'autoflowGMPReport', 'timeCreated' ) ? "date_format(nullif(timeCreated, 0), '%Y')" : 'NULL';
        foreach ( q_rows( "select $tc y, count(*) n from $D.autoflowGMPReport group by y" ) as $r ) {
            inc( $C[ 'gmp_reports_by_year' ], $r[ 'y' ] === null ? 'unknown' : $r[ 'y' ], intval( $r[ 'n' ] ) );
        }
    }
    ## Signature sets: the live table holds the pending ones. When the last
    ## signer signs, us_esigner_gmp copies the set to autoflowGMPReportEsignHistory
    ## and deletes it from the live table (ultrascan3 ba6c33cdc, Aug 2023), so
    ## completed sets are counted from the history table (v5).
    $joins = '';
    $years = [];
    foreach ( [ 'autoflowHistory' => 'h', 'autoflow' => 'a' ] as $t => $al ) {
        if ( has_t( $schema, $t ) && has_c( $schema, $t, 'ID' ) ) {
            $dc = array_values( array_filter( [ 'runStarted', 'created' ], function ( $c ) use ( $schema, $t ) { return has_c( $schema, $t, $c ); } ) );
            if ( $dc ) {
                $joins  .= " left join $D.`$t` $al on $al.ID = e.autoflowID";
                $years[] = "date_format(nullif(coalesce(" . implode( ', ', array_map( function ( $c ) use ( $al ) { return "$al.$c"; }, $dc ) ) . "), 0), '%Y')";
            }
        }
    }
    $yexpr = $years ? 'coalesce(' . implode( ', ', $years ) . ')' : 'NULL';
    foreach ( [ 'autoflowGMPReportEsign' => 'gmp_esign_by_year_status', 'autoflowGMPReportEsignHistory' => 'gmp_esign_history_by_year_status' ] as $et => $key ) {
        if ( has_t( $schema, $et ) && has_c( $schema, $et, 'eSignStatusAll' ) && has_c( $schema, $et, 'autoflowID' ) ) {
            $C[ $key ] = [];   ## keys "year/NO" and "year/YES"
            foreach ( q_rows( "select $yexpr y, e.eSignStatusAll s, count(*) n from $D.`$et` e$joins group by y, s" ) as $r ) {
                inc( $C[ $key ], ( $r[ 'y' ] === null ? 'unknown' : $r[ 'y' ] ) . '/' . $r[ 's' ], intval( $r[ 'n' ] ) );
            }
        }
    }
    if ( has_t( $schema, 'autoflowAnalysisVelMwl' ) ) {
        $C[ 'velmwl_analyses' ] = intval( q_value( "select count(*) from $D.autoflowAnalysisVelMwl" ) );
        if ( has_c( $schema, 'autoflowAnalysisVelMwl', 'speciesSelections' ) ) {
            $C[ 'velmwl_with_species_selection' ] = intval( q_value( "select count(*) from $D.autoflowAnalysisVelMwl where speciesSelections is not null" ) );
        }
    }
    if ( has_t( $schema, 'autoflowAnalysisABDE' ) && has_c( $schema, 'autoflowAnalysisABDE', 'etype' ) ) {
        $C[ 'abde_analyses_by_etype' ] = [];
        foreach ( q_rows( "select etype, count(*) n from $D.autoflowAnalysisABDE group by etype" ) as $r ) {
            $C[ 'abde_analyses_by_etype' ][ (string)$r[ 'etype' ] ] = intval( $r[ 'n' ] );
        }
    }
    foreach ( [ 'report', 'reportDocument', 'people' ] as $t ) {
        if ( has_t( $schema, $t ) ) {
            $C[ $t . '_rows' ] = intval( q_value( "select count(*) from $D.`$t`" ) );
        }
    }

    ## -------------------------------------------------- table sizes (approximate, from InnoDB statistics)
    $C[ 'table_bytes_approx' ] = [];
    foreach ( q_rows( "select TABLE_NAME t, DATA_LENGTH + INDEX_LENGTH b from information_schema.TABLES where TABLE_SCHEMA = " . sql_str( $db ) . " and TABLE_NAME in ('rawData','editedData','model','noise','timestate','reportDocument')" ) as $r ) {
        $C[ 'table_bytes_approx' ][ $r[ 't' ] ] = intval( $r[ 'b' ] );
    }

    ## -------------------------------------------------- per-dataset classes
    $app      = array_flip( $rules[ 'application_classes' ] );
    $excludes = [];
    foreach ( $rules[ 'classes' ] as $c ) {
        if ( !empty( $c[ 'exclude_if' ] ) ) {
            $excludes[ $c[ 'id' ] ] = $c[ 'exclude_if' ];
        }
    }
    $class_ids = array_merge( array_keys( $app ), [ 'standard_control', 'mwl', 'mwl_interaction', 'protein_other', 'unclassified' ] );
    $K = [];
    foreach ( $class_ids as $cid ) {
        $K[ $cid ] = [ 'datasets' => 0, 'datasets_sample_level' => 0, 'cell_channels' => [], 'experiments' => [], 'with_model' => 0, 'with_hpc_model' => 0, 'with_mc_model' => 0, 'datasets_by_max_speed' => [], 'datasets_by_optics' => [] ];
    }
    $C[ 'datasets_dense_buffer' ] = 0;
    $C[ 'datasets_run_level_only' ] = 0;
    $datasets = [];
    $exp_dg = [];   ## experiments with a density-gradient class on any (non-species-fit) dataset
    foreach ( $raw as $rid => $d ) {
        if ( $d[ 'ssf' ] ) {
            continue;   ## synthetic species-fit data: counted in ssf_*, not as samples
        }
        $sc = isset( $sol_cls[ $d[ 'sol' ] ] ) ? $sol_cls[ $d[ 'sol' ] ] : [ 'cls' => [], 'protein' => false, 'n_analyte' => 0, 'mixture' => false, 'dense' => false, 'aav_an' => false, 'grad' => false ];
        $sample = $sc[ 'cls' ] + match_classes( $rules, 'sample', $d[ 'cell' ], $cache );
        if ( isset( $exp[ $d[ 'exp' ] ] ) && strcasecmp( $exp[ $d[ 'exp' ] ][ 'type' ], 'buoyancy' ) === 0 ) {
            $sample[ 'density_gradient' ] = true;
        }
        $final = array_intersect_key( $sample, $app );
        $level = 'sample';
        if ( !$final ) {
            $run = isset( $exp_cls[ $d[ 'exp' ] ] ) ? array_intersect_key( $exp_cls[ $d[ 'exp' ] ], $app ) : [];
            if ( $run ) {
                $final = $run;
                $level = 'run';
                $C[ 'datasets_run_level_only' ]++;
            }
        }
        foreach ( $excludes as $cid => $ex ) {
            if ( isset( $final[ $cid ] ) && array_intersect_key( array_flip( $ex ), $final ) ) {
                unset( $final[ $cid ] );
            }
        }
        $all = $final;
        if ( isset( $sample[ 'standard_control' ] ) || ( isset( $exp_cls[ $d[ 'exp' ] ][ 'standard_control' ] ) ) ) {
            $all[ 'standard_control' ] = true;
        }
        if ( isset( $mwl_cc[ $d[ 'cc' ] ] ) ) {
            $all[ 'mwl' ] = true;
            if ( $sc[ 'mixture' ] || ( $d[ 'cell' ] !== '' && preg_match( $rules[ 'mixture_regex' ], $d[ 'cell' ] ) ) ) {
                $all[ 'mwl_interaction' ] = true;
            }
        }
        if ( !$final ) {
            $all[ $sc[ 'protein' ] ? 'protein_other' : 'unclassified' ] = true;
        }
        if ( $sc[ 'dense' ] ) {
            $C[ 'datasets_dense_buffer' ]++;
        }
        $m = isset( $dsm[ $rid ] ) ? $dsm[ $rid ] : null;
        foreach ( $all as $cid => $_ ) {
            $K[ $cid ][ 'datasets' ]++;
            if ( $level === 'sample' || !isset( $app[ $cid ] ) ) {
                $K[ $cid ][ 'datasets_sample_level' ]++;
            }
            $K[ $cid ][ 'cell_channels' ][ $d[ 'cc' ] ] = true;
            $K[ $cid ][ 'experiments' ][ $d[ 'exp' ] ] = true;
            inc( $K[ $cid ][ 'datasets_by_max_speed' ], isset( $exp_speed_bin[ $d[ 'exp' ] ] ) ? $exp_speed_bin[ $d[ 'exp' ] ] : 'unknown' );
            inc( $K[ $cid ][ 'datasets_by_optics' ], $d[ 'opt' ] );
            if ( $m ) {
                $K[ $cid ][ 'with_model' ]++;
                if ( $m[ 'hpc' ] ) $K[ $cid ][ 'with_hpc_model' ]++;
                if ( $m[ 'mc' ] ) $K[ $cid ][ 'with_mc_model' ]++;
            }
        }
        if ( isset( $final[ 'density_gradient' ] ) ) {
            $exp_dg[ $d[ 'exp' ] ] = true;
        }
        $datasets[ $rid ] = [ 'final' => array_keys( $final ), 'all' => array_keys( $all ), 'level' => $level, 'n_wl' => isset( $mwl_cc[ $d[ 'cc' ] ] ) ? $mwl_cc[ $d[ 'cc' ] ] : ( isset( $chan_wl[ $d[ 'cc' ] ] ) ? count( $chan_wl[ $d[ 'cc' ] ] ) : 0 ), 'n_analyte' => $sc[ 'n_analyte' ] ];
    }
    foreach ( $K as $cid => $k ) {
        $K[ $cid ][ 'cell_channels' ] = count( $k[ 'cell_channels' ] );
        $K[ $cid ][ 'experiments' ] = count( $k[ 'experiments' ] );
    }
    $C[ 'classes' ] = $K;

    ## ABDE cross-check (v3): velocity-typed experiments that look like ABDE.
    ## Evidence: a gradient-forming buffer or analyte (the item 5 test), and/or a
    ## density-gradient class on any dataset (sample- or run-level text).
    $C[ 'abde_like_velocity_experiments_by_year' ] = [];
    $C[ 'abde_like_velocity_by_evidence' ] = [];
    $C[ 'abde_like_velocity_multispeed' ] = 0;
    foreach ( $exp as $eid => $e ) {
        if ( $e[ 'ssf' ] || strcasecmp( $e[ 'type' ], 'velocity' ) !== 0 ) {
            continue;
        }
        $g = isset( $exp_grad[ $eid ] );
        $t = isset( $exp_dg[ $eid ] );
        if ( !$g && !$t ) {
            continue;
        }
        inc( $C[ 'abde_like_velocity_experiments_by_year' ], $e[ 'yr' ] );
        inc( $C[ 'abde_like_velocity_by_evidence' ], $g && $t ? 'both' : ( $g ? 'gradient_buffer_or_analyte' : 'density_gradient_text' ) );
        if ( isset( $exp_nsteps[ $eid ] ) && $exp_nsteps[ $eid ] > 1 ) {
            $C[ 'abde_like_velocity_multispeed' ]++;
        }
    }

    return [ 'counts' => $C, 'datasets' => $datasets, 'sketch' => $sketch ];
}

## ---------------------------------------------------------------- argument parsing

$u_argv = $argv;
array_shift( $u_argv );

$action        = null;
$action_file   = null;
$utils_dir     = $default_utils_dir;
$rules_file    = $default_rules;
$use_dbs       = [];
$exclude_dbs   = [];
$include_demo  = false;
$keep_names    = false;
$host_label    = gethostname();
$sketch_k      = 128;
$seed          = null;
$per_class     = 25;
$residual_n    = 100;
$anyargs       = false;

function set_action( $a, $f = null ) {
    global $action, $action_file;
    if ( $action !== null ) {
        error_exit( "give only one action (already have --$action)" );
    }
    $action      = $a;
    $action_file = $f;
}

function need_arg( &$u_argv, $arg ) {
    global $notes;
    array_shift( $u_argv );
    if ( !count( $u_argv ) || $u_argv[ 0 ] === '' ) {
        error_exit( "option '$arg' requires an argument\n$notes" );
    }
    return array_shift( $u_argv );
}

function need_int( &$u_argv, $arg, $min ) {
    $v = need_arg( $u_argv, $arg );
    if ( !preg_match( '/^\d+$/', $v ) || intval( $v ) < $min ) {
        error_exit( "option '$arg' needs an integer >= $min, got '$v'" );
    }
    return intval( $v );
}

while ( count( $u_argv ) && substr( $u_argv[ 0 ], 0, 1 ) == "-" ) {
    $anyargs = true;
    switch ( $arg = $u_argv[ 0 ] ) {
        case "--help":          echo $notes; exit;
        case "--census":        set_action( 'census', need_arg( $u_argv, $arg ) ); break;
        case "--sample-sheet":  set_action( 'sample-sheet', need_arg( $u_argv, $arg ) ); break;
        case "--score":         set_action( 'score', need_arg( $u_argv, $arg ) ); break;
        case "--list-dbs":      array_shift( $u_argv ); set_action( 'list-dbs' ); break;
        case "--utils-dir":     $utils_dir = need_arg( $u_argv, $arg ); break;
        case "--rules":         $rules_file = need_arg( $u_argv, $arg ); break;
        case "--db":            $use_dbs[] = need_arg( $u_argv, $arg ); break;
        case "--db-exclude":    $exclude_dbs[] = need_arg( $u_argv, $arg ); break;
        case "--include-demo":  array_shift( $u_argv ); $include_demo = true; break;
        case "--keep-db-names": array_shift( $u_argv ); $keep_names = true; break;
        case "--host-label":    $host_label = need_arg( $u_argv, $arg ); break;
        case "--sketch-k":      $sketch_k = need_int( $u_argv, $arg, 0 ); break;
        case "--seed":          $seed = need_int( $u_argv, $arg, 0 ); break;
        case "--per-class":     $per_class = need_int( $u_argv, $arg, 1 ); break;
        case "--residual":      $residual_n = need_int( $u_argv, $arg, 1 ); break;
        default:                error_exit( "unknown option '$arg'\n\n$notes" );
    }
}

if ( !$anyargs || count( $u_argv ) || $action === null ) {
    echo $notes;
    exit;
}

## ---------------------------------------------------------------- output-file safety

function refuse_unsafe_output( $file ) {
    if ( file_exists( $file ) ) {
        error_exit( "'$file' exists; refusing to overwrite it" );
    }
    $dir = realpath( dirname( $file ) );
    if ( $dir === false || !is_dir( $dir ) || !is_writable( $dir ) ) {
        error_exit( "the directory of '$file' does not exist or is not writable" );
    }
    foreach ( [ '/srv/www', '/var/www', '/htdocs' ] as $web ) {
        if ( strpos( $dir . '/', $web . '/' ) !== false ) {
            error_exit( "'$file' is under a web root ($web); write it elsewhere" );
        }
    }
}

function open_private( $file ) {
    refuse_unsafe_output( $file );
    $old = umask( 077 );
    $fh  = fopen( $file, 'x' );
    umask( $old );
    if ( !$fh ) {
        error_exit( "cannot create '$file'" );
    }
    return $fh;
}

## ---------------------------------------------------------------- score (no database)

function wilson( $x, $n ) {
    if ( $n == 0 ) {
        return [ null, null ];
    }
    $z = 1.96;
    $p = $x / $n;
    $den = 1 + $z * $z / $n;
    $mid = ( $p + $z * $z / ( 2 * $n ) ) / $den;
    $half = $z * sqrt( $p * ( 1 - $p ) / $n + $z * $z / ( 4 * $n * $n ) ) / $den;
    return [ max( 0, $mid - $half ), min( 1, $mid + $half ) ];
}

if ( $action === 'score' ) {
    $rules = load_rules( $rules_file );
    if ( !is_readable( $action_file ) ) {
        error_exit( "cannot read '$action_file'" );
    }
    $pop = [];
    $hdr = null;
    $rows = [];
    foreach ( file( $action_file, FILE_IGNORE_NEW_LINES ) as $line ) {
        if ( preg_match( '/^# stratum\t(\S+)\tpopulation\t(\d+)\tsampled\t(\d+)$/', $line, $m ) ) {
            $pop[ $m[ 1 ] ] = intval( $m[ 2 ] );
            continue;
        }
        if ( $line === '' || $line[ 0 ] === '#' ) {
            continue;
        }
        $f = explode( "\t", $line );
        if ( $hdr === null ) {
            $hdr = array_flip( $f );
            foreach ( [ 'stratum', 'predicted', 'truth' ] as $k ) {
                if ( !isset( $hdr[ $k ] ) ) {
                    error_exit( "sheet header lacks column '$k'" );
                }
            }
            continue;
        }
        $rows[] = $f;
    }
    if ( $hdr === null || !$pop ) {
        error_exit( "'$action_file' is not a census sample sheet" );
    }
    $valid = array_flip( array_merge( $rules[ 'application_classes' ], [ 'none' ] ) );
    $labelled = [];
    $unlabelled = 0;
    foreach ( $rows as $i => $f ) {
        $truth = trim( isset( $f[ $hdr[ 'truth' ] ] ) ? $f[ $hdr[ 'truth' ] ] : '' );
        if ( $truth === '' ) {
            $unlabelled++;
            continue;
        }
        $t = [];
        foreach ( preg_split( '/[\s,;]+/', strtolower( $truth ), -1, PREG_SPLIT_NO_EMPTY ) as $c ) {
            if ( !isset( $valid[ $c ] ) ) {
                error_exit( "row " . ( $i + 1 ) . ": truth label '$c' is not an application class or 'none'" );
            }
            if ( $c !== 'none' ) {
                $t[ $c ] = true;
            }
        }
        $p = [];
        foreach ( preg_split( '/[\s,;]+/', $f[ $hdr[ 'predicted' ] ], -1, PREG_SPLIT_NO_EMPTY ) as $c ) {
            $p[ $c ] = true;
        }
        $s = $f[ $hdr[ 'stratum' ] ];
        if ( !isset( $pop[ $s ] ) ) {
            error_exit( "row " . ( $i + 1 ) . ": stratum '$s' has no population line" );
        }
        $labelled[] = [ 's' => $s, 't' => $t, 'p' => $p ];
    }
    $n_s = [];
    foreach ( $labelled as $r ) {
        inc( $n_s, $r[ 's' ] );
    }
    printf( "census sample sheet score: %d rows labelled, %d not labelled\n", count( $labelled ), $unlabelled );
    printf( "weights: each stratum's rows stand for its population (population / labelled rows)\n\n" );
    printf( "%-18s %9s %10s %9s %22s %10s %12s\n", "class", "predicted", "precision", "recall", "precision 95% (own s.)", "own n", "est. true N" );
    foreach ( $rules[ 'application_classes' ] as $c ) {
        $A = $P = $T = 0.0;
        $own_x = $own_n = 0;
        foreach ( $labelled as $r ) {
            $w = $pop[ $r[ 's' ] ] / $n_s[ $r[ 's' ] ];
            $ip = isset( $r[ 'p' ][ $c ] );
            $it = isset( $r[ 't' ][ $c ] );
            if ( $ip ) $P += $w;
            if ( $it ) $T += $w;
            if ( $ip && $it ) $A += $w;
            if ( $r[ 's' ] === $c ) {
                $own_n++;
                if ( $it ) $own_x++;
            }
        }
        list( $lo, $hi ) = wilson( $own_x, $own_n );
        printf( "%-18s %9.0f %10s %9s %22s %10d %12.0f\n", $c, $P,
                $P > 0 ? sprintf( '%.3f', $A / $P ) : '-',
                $T > 0 ? sprintf( '%.3f', $A / $T ) : '-',
                $lo === null ? '-' : sprintf( '%.3f-%.3f', $lo, $hi ),
                $own_n, $T );
    }
    exit;
}

## ---------------------------------------------------------------- database actions

$rules = load_rules( $rules_file );
$cfg   = "$utils_dir/db_config.php";
if ( !is_readable( $cfg ) ) {
    error_exit( "cannot read '$cfg'" );
}
if ( fileperms( $cfg ) & 0077 ) {
    error_exit( "permissions on '$cfg' are too lenient; expected 600" );
}
$dbhost = $user = $passwd = null;
require $cfg;
if ( $dbhost === null || $user === null ) {
    error_exit( "'$cfg' does not set \$dbhost and \$user" );
}
$link = mysqli_connect( $dbhost, $user, $passwd );
if ( !$link ) {
    error_exit( "could not connect to the database server: " . mysqli_connect_error() );
}
mysqli_set_charset( $link, 'utf8' );
if ( !mysqli_query( $link, "SET SESSION TRANSACTION READ ONLY" ) ) {
    error_exit( "could not make the session read-only: " . mysqli_error( $link ) );
}

$existing = [];
foreach ( q_rows( "show databases like 'uslims3\\_%'" ) as $r ) {
    $name = array_values( $r )[ 0 ];
    if ( $name !== 'uslims3_global' && preg_match( '/^uslims3_[A-Za-z0-9_]+$/', $name ) ) {
        $existing[] = $name;
    }
}
sort( $existing );
if ( $use_dbs ) {
    $missing = array_diff( $use_dbs, $existing );
    if ( $missing ) {
        error_exit( "database(s) not found: " . implode( ', ', $missing ) );
    }
    $dbs = array_values( array_intersect( $existing, $use_dbs ) );
} else {
    $dbs = $existing;
}
$dbs = array_values( array_filter( $dbs, function ( $d ) use ( $exclude_dbs, $include_demo ) {
    return !in_array( $d, $exclude_dbs, true ) && ( $include_demo || $d !== 'uslims3_Demo' );
} ) );

if ( $action === 'list-dbs' ) {
    foreach ( $dbs as $d ) {
        echo "$d\n";
    }
    exit;
}

$salt = getenv( 'USLIMS_CENSUS_SALT' );
$opts = [ 'sketch_k' => $sketch_k ];

if ( $action === 'census' ) {
    refuse_unsafe_output( $action_file );
    $out = [
        'census_version' => $census_version,
        'rules_version'  => $rules[ 'rules_version' ],
        'rules_sha256'   => $rules[ 'sha256' ],
        'host'           => $host_label,
        'collected_utc'  => gmdate( 'Y-m-d\TH:i:s\Z' ),
        'php_version'    => PHP_VERSION,
        'mysql_version'  => mysqli_get_server_info( $link ),
        'options'        => [ 'mwl_min_wavelengths' => $rules[ 'mwl_min_wavelengths' ], 'small_molecule_max_mw' => $rules[ 'small_molecule_max_mw' ], 'dense_buffer_min_density' => $rules[ 'dense_buffer_min_density' ], 'sketch_k' => $sketch_k, 'include_demo' => $include_demo, 'excluded' => count( $exclude_dbs ) ],
        'databases'      => [],
    ];
    foreach ( $dbs as $i => $db ) {
        $t0 = microtime( true );
        note( sprintf( "[%d/%d] %s", $i + 1, count( $dbs ), $db ) );
        $r = census_db( $db, $rules, $opts );
        $entry = [
            'db'        => $keep_names ? $db : sprintf( 'db%03d', $i + 1 ),
            'name_hash' => ( $salt !== false && $salt !== '' ) ? substr( hash( 'sha256', $salt . '|' . $db ), 0, 16 ) : null,
            'seconds'   => round( microtime( true ) - $t0, 1 ),
            'sketch'    => isset( $r[ 'sketch' ] ) ? array_map( 'strval', $r[ 'sketch' ] ) : [],
            'counts'    => $r[ 'counts' ],
        ];
        $out[ 'databases' ][] = $entry;
    }
    $fh = open_private( $action_file );
    fwrite( $fh, json_encode( $out, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_PARTIAL_OUTPUT_ON_ERROR ) . "\n" );
    fclose( $fh );
    note( "wrote $action_file (" . count( $dbs ) . " databases)" );
    exit;
}

## ---------------------------------------------------------------- sample sheet

if ( $action === 'sample-sheet' ) {
    if ( $seed === null ) {
        error_exit( "--sample-sheet needs --seed n" );
    }
    refuse_unsafe_output( $action_file );
    $opts[ 'sketch_k' ] = 0;
    $all = [];   ## [ db, rawDataID, final classes, all classes, n_wl, n_analyte ]
    $pop = [];
    foreach ( $dbs as $i => $db ) {
        note( sprintf( "[%d/%d] %s", $i + 1, count( $dbs ), $db ) );
        $r = census_db( $db, $rules, $opts );
        foreach ( $r[ 'datasets' ] as $rid => $d ) {
            $all[] = [ $db, $rid, $d[ 'final' ], $d[ 'all' ], $d[ 'n_wl' ], $d[ 'n_analyte' ], $d[ 'level' ] ];
            foreach ( $d[ 'final' ] as $c ) {
                inc( $pop, $c );
            }
        }
    }
    ## Disjoint strata: a dataset's stratum is its rarest predicted application class,
    ## else protein_other or unclassified.
    $strata = [];
    foreach ( $all as $j => $d ) {
        $s = null;
        foreach ( $d[ 2 ] as $c ) {
            if ( $s === null || $pop[ $c ] < $pop[ $s ] ) {
                $s = $c;
            }
        }
        if ( $s === null ) {
            $s = in_array( 'protein_other', $d[ 3 ], true ) ? 'protein_other' : 'unclassified';
        }
        $strata[ $s ][] = $j;
    }
    mt_srand( $seed );
    $chosen = [];
    $plan = [];
    ksort( $strata );
    foreach ( $strata as $s => $members ) {
        $n = in_array( $s, [ 'protein_other', 'unclassified' ], true ) ? $residual_n : $per_class;
        $n = min( $n, count( $members ) );
        for ( $k = count( $members ) - 1; $k > 0; $k-- ) {   ## Fisher-Yates
            $x = mt_rand( 0, $k );
            $tmp = $members[ $k ]; $members[ $k ] = $members[ $x ]; $members[ $x ] = $tmp;
        }
        $plan[ $s ] = [ count( $members ), $n ];
        foreach ( array_slice( $members, 0, $n ) as $j ) {
            $chosen[] = [ $s, $j ];
        }
    }
    ## Order rows randomly too, so a reviewer does not see the strata in blocks.
    for ( $k = count( $chosen ) - 1; $k > 0; $k-- ) {
        $x = mt_rand( 0, $k );
        $tmp = $chosen[ $k ]; $chosen[ $k ] = $chosen[ $x ]; $chosen[ $x ] = $tmp;
    }

    $fh = open_private( $action_file );
    fwrite( $fh, "# lims_census sample sheet: FREE TEXT FROM USER DATA. Keep on this host; delete when scored.\n" );
    fwrite( $fh, "# host\t$host_label\trules_version\t{$rules['rules_version']}\tseed\t$seed\n" );
    fwrite( $fh, "# Fill the truth column with the application classes that apply (comma-separated ids) or 'none'.\n" );
    fwrite( $fh, "# Ids: " . implode( ',', $rules[ 'application_classes' ] ) . "\n" );
    foreach ( $plan as $s => $p ) {
        fwrite( $fh, "# stratum\t$s\tpopulation\t{$p[0]}\tsampled\t{$p[1]}\n" );
    }
    $cols = [ 'row', 'stratum', 'db', 'rawDataID', 'predicted', 'evidence', 'wavelengths_in_channel', 'n_analytes', 'analytes', 'solution', 'buffer', 'cell_text', 'run_text', 'project_text', 'truth' ];
    fwrite( $fh, implode( "\t", $cols ) . "\n" );
    $rowno = 0;
    foreach ( $chosen as $c ) {
        list( $s, $j ) = $c;
        list( $db, $rid, $final, $allc, $nwl, $nan, $level ) = $all[ $j ];
        $D = db_ident( $db );
        $schema = schema_of( $db );
        $lc = ( has_c( $schema, 'rawData', 'label' ) ? 'label' : "''" ) . ' label, ' . ( has_c( $schema, 'rawData', 'comment' ) ? 'comment' : "''" ) . ' comment';
        $rr = q_rows( "select experimentID, solutionID, $lc from $D.rawData where rawDataID = " . intval( $rid ) );
        if ( !$rr ) {
            note( "$db rawDataID $rid is gone since the first pass; skipped" );
            continue;
        }
        $rr = $rr[ 0 ];
        $sol = q_rows( "select description" . ( has_c( $schema, 'solution', 'notes' ) ? ', notes' : ", '' notes" ) . " from $D.solution where solutionID = " . intval( $rr[ 'solutionID' ] ) );
        $an = has_t( $schema, 'solutionAnalyte' ) && has_t( $schema, 'analyte' ) ? q_rows( "select a.type, a.molecularWeight, a.description from $D.solutionAnalyte sa join $D.analyte a on a.analyteID = sa.analyteID where sa.solutionID = " . intval( $rr[ 'solutionID' ] ) ) : [];
        $bu = has_t( $schema, 'solutionBuffer' ) ? q_rows( "select b.description, b.density from $D.solutionBuffer sb join $D.buffer b on b.bufferID = sb.bufferID where sb.solutionID = " . intval( $rr[ 'solutionID' ] ) ) : [];
        $ex = q_rows( "select runID, label, comment, projectID from $D.experiment where experimentID = " . intval( $rr[ 'experimentID' ] ) );
        $pr = [];
        if ( $ex && $ex[ 0 ][ 'projectID' ] !== null && has_t( $schema, 'project' ) ) {
            $pr = q_rows( "select description, goals, molecules from $D.project where projectID = " . intval( $ex[ 0 ][ 'projectID' ] ) );
        }
        $fields = [
            ++$rowno, $s, $db, $rid,
            implode( ',', $final ), $level, $nwl, $nan,
            one_line( implode( ' ; ', array_map( function ( $a ) { return $a[ 'type' ] . '|' . $a[ 'molecularWeight' ] . '|' . $a[ 'description' ]; }, $an ) ) ),
            one_line( $sol ? $sol[ 0 ][ 'description' ] . ' | ' . $sol[ 0 ][ 'notes' ] : '' ),
            one_line( implode( ' ; ', array_map( function ( $b ) { return $b[ 'description' ] . ' (density ' . $b[ 'density' ] . ')'; }, $bu ) ) ),
            one_line( $rr[ 'label' ] . ' | ' . $rr[ 'comment' ] ),
            one_line( $ex ? $ex[ 0 ][ 'runID' ] . ' | ' . $ex[ 0 ][ 'label' ] . ' | ' . $ex[ 0 ][ 'comment' ] : '' ),
            one_line( $pr ? implode( ' | ', $pr[ 0 ] ) : '' ),
            '',
        ];
        fwrite( $fh, implode( "\t", $fields ) . "\n" );
    }
    fclose( $fh );
    note( "wrote $action_file: $rowno rows, mode 600. It holds free text: keep it on this host." );
    exit;
}
