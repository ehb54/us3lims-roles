-- synthetic_data.sql
--
-- SYNTHETIC test rows for lims_census.php. No real data. Loaded into a
-- throwaway MariaDB 10.3 container on top of us3.sql (its SOURCE lines removed).
-- The expected census of this database is tests/expected_census.json.

SET FOREIGN_KEY_CHECKS = 0;

INSERT INTO project (projectID, projectGUID, goals, molecules, description, status) VALUES
 (1, '00000000-0000-0000-0001-000000000001', 'empty full ratio', 'capsids', 'AAV gene therapy capsid ratios', 'submitted'),
 (2, '00000000-0000-0000-0001-000000000002', 'aggregation', 'IgG', 'antibody aggregation', 'submitted');

INSERT INTO lab (labID, labGUID, name) VALUES (1, '00000000-0000-0000-0002-000000000001', 'Synthetic lab');

INSERT INTO instrument (instrumentID, labID, name, optimaHost, opsys1, opsys2, opsys3) VALUES
 (101, 1, 'Optima AUC', '10.0.0.5', 'UV/visible', 'Rayleigh Interference', '(not installed)'),
 (102, 1, 'XL-A', NULL, 'UV/visible', '(not installed)', '(not installed)');

INSERT INTO experiment (experimentID, projectID, runID, labID, instrumentID, type, runType, dateBegin, runTemp, label, comment) VALUES
 (1, 1,    'AAVrun1',       1, 101, 'velocity',    'RA', '2025-03-01', 20,   'run one',   ''),
 (2, 2,    'mAb_IgG1_2024', 1, 102, 'velocity',    'IP', '2024-06-01', 20.1, '',          ''),
 (3, NULL, 'ABDE_test',     1, 101, 'buoyancy',    'RA', '2026-01-10', 20,   '',          ''),
 (4, NULL, 'LNP-D2O',       1, 101, 'velocity',    'RA', '2025-09-09', 25,   '',          ''),
 (5, NULL, 'calib',         1, 102, 'calibration', 'RI', '2012-05-05', NULL, '',          '');

INSERT INTO speedstep (experimentID, scans, durationhrs, durationmins, delayhrs, delaymins, rotorspeed, acceleration, accelerflag, w2tfirst, w2tlast, timefirst, timelast, setspeed, avgspeed, speedsdev) VALUES
 (1, 100, 10, 0, 0, 0, 40000, 400, 1, 0, 0, 0, 0, 40000, 40000, 0),
 (2, 100,  4, 0, 0, 0, 45000, 400, 1, 0, 0, 0, 0, 45000, 45000, 0),
 (3, 100, 20, 0, 0, 0, 45000, 400, 1, 0, 0, 0, 0, 45000, 45000, 0),
 (3, 100, 20, 0, 0, 0, 60000, 400, 1, 0, 0, 0, 0, 60000, 60000, 0),
 (4, 100, 14, 0, 0, 0, 30000, 400, 1, 0, 0, 0, 0, 30000, 30000, 0);

INSERT INTO analyte (analyteID, analyteGUID, type, description, molecularWeight, gradientForming) VALUES
 (1, '00000000-0000-0000-0003-000000000001', 'Protein', 'VP1/2/3 capsid proteins', 0,      0),
 (2, '00000000-0000-0000-0003-000000000002', 'DNA',     'ssDNA genome',            0,      0),
 (3, '00000000-0000-0000-0003-000000000003', 'Protein', 'unknown protein',         50000,  0),
 (4, '00000000-0000-0000-0003-000000000004', 'Protein', 'trastuzumab',             148000, 0),
 (5, '00000000-0000-0000-0003-000000000005', 'Protein', 'bovine serum albumin',    66400,  0),
 (6, '00000000-0000-0000-0003-000000000006', 'Protein', 'AAV9 capsid',             0,      0),
 (7, '00000000-0000-0000-0003-000000000007', 'Other',   'mRNA-LNP',                0,      0),
 (8, '00000000-0000-0000-0003-000000000008', 'Other',   'fluorescein sodium',      332,    0),
 (9, '00000000-0000-0000-0003-000000000009', 'Other',   'dextran',                 500000, 0);

INSERT INTO spectrum (componentID, componentType, opticsType, lambda, molarCoefficient) VALUES
 (1, 'Analyte', 'Extinction', 230, 1.0), (1, 'Analyte', 'Extinction', 280, 0.5),
 (2, 'Analyte', 'Extinction', 260, 1.0);

INSERT INTO buffer (bufferID, bufferGUID, description, density, viscosity, pH) VALUES
 (1, '00000000-0000-0000-0004-000000000001', 'PBS pH 7.4',    1.0005, 1.0, 7.4),
 (2, '00000000-0000-0000-0004-000000000002', '50% D2O PBS',   1.06,   1.1, 7.4),
 (3, '00000000-0000-0000-0004-000000000003', 'CsCl gradient', 1.30,   1.2, 7.4);

INSERT INTO bufferComponent (bufferComponentID, units, description, gradientForming) VALUES
 (900001, 'mM', 'D2O', 0),
 (900002, 'mM', 'Cesium chloride', 1);

INSERT INTO bufferLink (bufferID, bufferComponentID, concentration) VALUES (2, 900001, 50), (3, 900002, 1000);

INSERT INTO solution (solutionID, solutionGUID, description, notes) VALUES
 (1, '00000000-0000-0000-0005-000000000001', 'AAV8 full capsid',     ''),
 (2, '00000000-0000-0000-0005-000000000002', 'sample 1',             ''),
 (3, '00000000-0000-0000-0005-000000000003', 'trastuzumab 1 mg/ml',  ''),
 (4, '00000000-0000-0000-0005-000000000004', 'BSA',                  ''),
 (5, '00000000-0000-0000-0005-000000000005', 'AAV9 in CsCl',         ''),
 (6, '00000000-0000-0000-0005-000000000006', 'LNP lot 7',            ''),
 (7, '00000000-0000-0000-0005-000000000007', 'fluorescein',          ''),
 (8, '00000000-0000-0000-0005-000000000008', 'dextran T500 in PBS',  ''),
 (9, '00000000-0000-0000-0005-000000000009', 'polystyrene latex',    '');

INSERT INTO solutionAnalyte (solutionID, analyteID, amount) VALUES
 (1, 1, 1), (1, 2, 1), (2, 3, 1), (3, 4, 1), (4, 5, 1), (5, 6, 1), (6, 7, 1), (7, 8, 1), (8, 9, 1);

INSERT INTO solutionBuffer (solutionID, bufferID) VALUES
 (1, 1), (2, 1), (3, 1), (4, 1), (5, 3), (6, 2), (7, 1), (8, 1);

INSERT INTO rawData (rawDataID, rawDataGUID, label, filename, experimentID, solutionID, channelID, comment) VALUES
 (1,  '00000000-0000-0000-0006-000000000001', '', 'AAVrun1.RA.1.A.230.auc',       1, 1, 1, ''),
 (2,  '00000000-0000-0000-0006-000000000002', '', 'AAVrun1.RA.1.A.260.auc',       1, 1, 1, ''),
 (3,  '00000000-0000-0000-0006-000000000003', '', 'AAVrun1.RA.1.A.280.auc',       1, 1, 1, ''),
 (4,  '00000000-0000-0000-0006-000000000004', '', 'AAVrun1.RA.1.A.300.auc',       1, 1, 1, ''),
 (5,  '00000000-0000-0000-0006-000000000005', '', 'AAVrun1.RA.1.A.340.auc',       1, 1, 1, ''),
 (6,  '00000000-0000-0000-0006-000000000006', 'cell 2', 'AAVrun1.RA.2.A.260.auc', 1, 2, 2, ''),
 (7,  '00000000-0000-0000-0006-000000000007', 'cell 2', 'AAVrun1.RA.2.A.280.auc', 1, 2, 2, ''),
 (8,  '00000000-0000-0000-0006-000000000008', '', 'mAb_IgG1_2024.IP.1.A.660.auc', 2, 3, 1, ''),
 (9,  '00000000-0000-0000-0006-000000000009', '', 'mAb_IgG1_2024.IP.2.A.660.auc', 2, 4, 2, ''),
 (10, '00000000-0000-0000-0006-000000000010', '', 'ABDE_test.RA.1.A.280.auc',     3, 5, 1, ''),
 (11, '00000000-0000-0000-0006-000000000011', '', 'LNP-D2O.RA.1.A.260.auc',       4, 6, 1, ''),
 (12, '00000000-0000-0000-0006-000000000012', '', 'LNP-D2O.RA.2.A.280.auc',       4, 7, 2, ''),
 (13, '00000000-0000-0000-0006-000000000013', '', 'calib.RI.1.A.280.auc',         5, 8, 1, ''),
 (14, '00000000-0000-0000-0006-000000000014', '', '',                             5, 9, 2, '');

-- editedDataID 1 is the schema's special UNASSIGNED row; edits 2..13 belong to rawData 1..12.
INSERT INTO editedData (editedDataID, rawDataID, editGUID, label, filename) VALUES
 (2,  1,  '00000000-0000-0000-0007-000000000002', '', 'e2'),
 (3,  2,  '00000000-0000-0000-0007-000000000003', '', 'e3'),
 (4,  3,  '00000000-0000-0000-0007-000000000004', '', 'e4'),
 (5,  4,  '00000000-0000-0000-0007-000000000005', '', 'e5'),
 (6,  5,  '00000000-0000-0000-0007-000000000006', '', 'e6'),
 (7,  6,  '00000000-0000-0000-0007-000000000007', '', 'e7'),
 (8,  7,  '00000000-0000-0000-0007-000000000008', '', 'e8'),
 (9,  8,  '00000000-0000-0000-0007-000000000009', '', 'e9'),
 (10, 9,  '00000000-0000-0000-0007-000000000010', '', 'e10'),
 (11, 10, '00000000-0000-0000-0007-000000000011', '', 'e11'),
 (12, 11, '00000000-0000-0000-0007-000000000012', '', 'e12'),
 (13, 12, '00000000-0000-0000-0007-000000000013', '', 'e13');

INSERT INTO model (modelID, editedDataID, modelGUID, MCIteration, variance, description, globalType) VALUES
 (1,  2,   '00000000-0000-0000-0008-000000000001', 1,  1.2e-5, 'AAVrun1.1A230.e2503011200_a2503011300_2DSA_000101_i01.model', 'NORMAL'),
 (2,  3,   '00000000-0000-0000-0008-000000000002', 1,  1.2e-5, 'AAVrun1.1A260.e2503011200_a2503011300_2DSA_000101_i01.model', 'NORMAL'),
 (3,  3,   '00000000-0000-0000-0008-000000000003', 1,  2.0e-5, 'AAVrun1.1A260.e2503011200_a2503011400_PCSA-SL-MC_local_mc0002.model', 'NORMAL'),
 (4,  4,   '00000000-0000-0000-0008-000000000004', 1,  1.2e-5, 'AAVrun1.1A280.e2503011200_a2503011300_2DSA_000101_i01.model', 'NORMAL'),
 (5,  4,   '00000000-0000-0000-0008-000000000005', 50, 4.4e-6, 'AAVrun1.1A280.e2503011200_a2503011500_2DSA-MC_000102_mc0001.model', 'NORMAL'),
 (6,  5,   '00000000-0000-0000-0008-000000000006', 1,  1.2e-5, 'AAVrun1.1A300.e2503011200_a2503011300_2DSA_000101_i01.model', 'NORMAL'),
 (7,  6,   '00000000-0000-0000-0008-000000000007', 1,  1.2e-5, 'AAVrun1.1A340.e2503011200_a2503011300_2DSA_000101_i01.model', 'NORMAL'),
 (8,  9,   '00000000-0000-0000-0008-000000000008', 1,  4.4e-4, 'mAb_IgG1_2024.1A660.e2406011200_a2406011300_2DSA-FM-IT_000110_i03-m59870.model', 'MENISCUS'),
 (9,  10,  '00000000-0000-0000-0008-000000000009', 1,  1.1e-3, 'weird description', 'NORMAL'),
 (10, 11,  '00000000-0000-0000-0008-000000000010', 1,  1.2e-4, 'ABDE_test.1A280.e2601101200_a2601101300_GA_000120_i01.model', 'NORMAL'),
 (11, 12,  '00000000-0000-0000-0008-000000000011', 1,  9.5e-6, 'LNP-D2O.1A260.e2509091200_a2509091300_2DSA-CG_000130_i01.model', 'NORMAL'),
 (12, 13,  '00000000-0000-0000-0008-000000000012', 1,  1.1e-6, 'LNP-D2O.2A280.e2509091200_a2509091300_2DSA-GL_000150_i01.model', 'GLOBAL'),
 (13, 999, '00000000-0000-0000-0008-000000000013', 1,  1.0e-5, 'x.1A280.e1_a1_2DSA_000001_i01.model', 'NORMAL');

INSERT INTO noise (noiseGUID, editedDataID, modelID, noiseType, description) VALUES
 ('00000000-0000-0000-0009-000000000001', 2, 1, 'ti_noise', 'n1'),
 ('00000000-0000-0000-0009-000000000002', 3, 2, 'ri_noise', 'n2');

INSERT INTO HPCAnalysisRequest (HPCAnalysisRequestID, HPCAnalysisRequestGUID, investigatorGUID, submitterGUID, experimentID, editXMLFilename, submitTime, clusterName, method) VALUES
 (101, '00000000-0000-0000-000a-000000000001', 'inv-1', 'inv-1', 1, 'e', '2025-03-01 13:00:00', 'c', '2DSA'),
 (102, '00000000-0000-0000-000a-000000000002', 'inv-1', 'inv-1', 1, 'e', '2025-03-01 15:00:00', 'c', '2DSA'),
 (120, '00000000-0000-0000-000a-000000000003', 'inv-2', 'inv-2', 3, 'e', '2026-01-10 13:00:00', 'c', 'GA'),
 (130, '00000000-0000-0000-000a-000000000004', 'inv-2', 'inv-2', 4, 'e', '2025-09-09 13:00:00', 'c', '2DSA_CG');

INSERT INTO HPCAnalysisResult (HPCAnalysisRequestID, startTime, queueStatus, wallTime, CPUTime, CPUCount) VALUES
 (101, '2025-03-01 13:00:00', 'completed', 900, 3600, 4),
 (102, '2025-03-01 15:00:00', 'completed', 900, 3600, 4),
 (120, '2026-01-10 13:00:00', 'completed', 900, 3600, 4),
 (130, '2025-09-09 13:00:00', 'failed',    0,   0,    4);

INSERT INTO autoflow (ID, expType, gmpRun, status, corrRadii, expAborted, devRecord) VALUES
 (1, 'VELOCITY-MWL', 'NO',  'REPORT', 'YES', 'NO', 'NO'),
 (2, 'VELOCITY',     'YES', 'REPORT', 'YES', 'NO', 'NO');
INSERT INTO autoflowHistory (ID, expType, gmpRun, status, corrRadii, expAborted, devRecord) VALUES
 (3, 'ABDE', 'YES', 'E-SIGNATURES', 'YES', 'NO', 'NO');
INSERT INTO autoflowAnalysisABDE (autoflowID, etype) VALUES (3, 'MWL');


-- v2 additions: AAV, gradient, multi-wavelength and species-fit rows.

-- People linked to experiments: two on the ABDE run (experiment 3), one on run 1.
INSERT INTO experimentPerson (experimentID, personID) VALUES (3, 1), (3, 2), (1, 1);

-- An MWL species-fit run as us_mwl_species_fit writes it (SSF-<runID>, species 001, 002),
-- with a 2DSA-CG and a 2DSA model.
INSERT INTO experiment (experimentID, projectID, runID, labID, instrumentID, type, runType, dateBegin, runTemp, label, comment) VALUES
 (6, NULL, 'SSF-AAVrun1', 1, 101, 'velocity', 'RA', '2025-03-02', 20, '', '');
INSERT INTO rawData (rawDataID, rawDataGUID, label, filename, experimentID, solutionID, channelID, comment) VALUES
 (15, '00000000-0000-0000-0006-000000000015', '', 'SSF-AAVrun1.RA.1.A.001.auc', 6, 1, 1, ''),
 (16, '00000000-0000-0000-0006-000000000016', '', 'SSF-AAVrun1.RA.1.A.002.auc', 6, 1, 1, '');
INSERT INTO editedData (editedDataID, rawDataID, editGUID, label, filename) VALUES
 (14, 15, '00000000-0000-0000-0007-000000000014', '', 'e14'),
 (15, 16, '00000000-0000-0000-0007-000000000015', '', 'e15');
INSERT INTO model (modelID, editedDataID, modelGUID, MCIteration, variance, description, globalType) VALUES
 (14, 14, '00000000-0000-0000-0008-000000000014', 1, 1.2e-5, 'SSF-AAVrun1.1A001.e2503021200_a2503021300_2DSA-CG_000140_i01.model', 'NORMAL'),
 (15, 15, '00000000-0000-0000-0008-000000000015', 1, 1.2e-5, 'SSF-AAVrun1.1A002.e2503021200_a2503021300_2DSA_000141_i01.model', 'NORMAL');

-- Dates on the automated runs, and a VEL-MWL analysis with species selections.
UPDATE autoflow SET runStarted = '2025-03-01 10:00:00' WHERE ID = 1;
UPDATE autoflow SET runStarted = '2024-06-01 10:00:00' WHERE ID = 2;
UPDATE autoflowHistory SET runStarted = '2026-01-10 10:00:00' WHERE ID = 3;
INSERT INTO autoflowAnalysisVelMwl (autoflowID, speciesSelections) VALUES (1, '{"1A": ["capsid", "genome"]}');


-- v3 additions: ABDE work imported as velocity (tickets #133, #413).
-- Experiment 7: a multi-speed AAV run in a CsCl buffer, typed velocity (gradient buffer and density-gradient text).
-- Experiment 8: a run named ABDE, typed velocity, with an uninformative sample (density-gradient text only, run-level).
INSERT INTO experiment (experimentID, projectID, runID, labID, instrumentID, type, runType, dateBegin, runTemp, label, comment) VALUES
 (7, NULL, 'AAV_CsCl_multispeed', 1, 101, 'velocity', 'RA', '2025-11-01', 20, '', ''),
 (8, NULL, 'ABDE-reimport',       1, 102, 'velocity', 'RA', '2024-02-02', 20, '', '');
INSERT INTO speedstep (experimentID, scans, durationhrs, durationmins, delayhrs, delaymins, rotorspeed, acceleration, accelerflag, w2tfirst, w2tlast, timefirst, timelast, setspeed, avgspeed, speedsdev) VALUES
 (7, 100, 10, 0, 0, 0, 50000, 400, 1, 0, 0, 0, 0, 50000, 50000, 0),
 (7, 100, 10, 0, 0, 0, 60000, 400, 1, 0, 0, 0, 0, 60000, 60000, 0),
 (8, 100,  8, 0, 0, 0, 45000, 400, 1, 0, 0, 0, 0, 45000, 45000, 0);
INSERT INTO analyte (analyteID, analyteGUID, type, description, molecularWeight, gradientForming) VALUES
 (10, '00000000-0000-0000-0003-000000000010', 'Protein', 'AAV5 capsid', 0, 0);
INSERT INTO solution (solutionID, solutionGUID, description, notes) VALUES
 (10, '00000000-0000-0000-0005-000000000010', 'AAV5 sample', '');
INSERT INTO solutionAnalyte (solutionID, analyteID, amount) VALUES (10, 10, 1);
INSERT INTO solutionBuffer (solutionID, bufferID) VALUES (10, 3);
INSERT INTO rawData (rawDataID, rawDataGUID, label, filename, experimentID, solutionID, channelID, comment) VALUES
 (17, '00000000-0000-0000-0006-000000000017', '', 'AAV_CsCl_multispeed.RA.1.A.280.auc', 7, 10, 1, ''),
 (18, '00000000-0000-0000-0006-000000000018', '', 'ABDE-reimport.RA.1.A.260.auc',       8, 2,  1, '');


-- v4 additions: GMP reports and e-signature sets.
-- Report years come from timeCreated. Signature-set years come from the run with the same ID:
-- 3 is in autoflowHistory (2026), 2 is in autoflow (2024), 98 and 99 are in neither (unknown).
-- As in us_esigner_gmp, the live table holds only pending sets (NO); a completed set (YES)
-- is moved to autoflowGMPReportEsignHistory, whose ID is copied from the live row.
INSERT INTO autoflowGMPReport (autoflowHistoryID, autoflowHistoryName, protocolName, timeCreated) VALUES
 (3, 'h3', 'p', '2026-01-11 10:00:00'),
 (2, 'h2', 'p', '2025-06-02 10:00:00');
INSERT INTO autoflowGMPReportEsign (autoflowID, autoflowName, eSignStatusAll) VALUES
 (2,  'a2',  'NO'),
 (99, 'a99', 'NO');
INSERT INTO autoflowGMPReportEsignHistory (ID, autoflowID, autoflowName, eSignStatusAll) VALUES
 (10, 3,  'a3',  'YES'),
 (11, 98, 'a98', 'YES');

SET FOREIGN_KEY_CHECKS = 1;
