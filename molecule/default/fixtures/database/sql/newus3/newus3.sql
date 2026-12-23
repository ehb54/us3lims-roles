CREATE TABLE people (
  id INT PRIMARY KEY AUTO_INCREMENT,
  username VARCHAR(64), fname VARCHAR(64), lname VARCHAR(64),
  address VARCHAR(64), city VARCHAR(64), state VARCHAR(32), zip VARCHAR(16),
  country VARCHAR(32), phone VARCHAR(32), email VARCHAR(128),
  activated INT, organization VARCHAR(128), password VARCHAR(64), userlevel INT
);
INSERT INTO people (id) VALUES (42);
CREATE TABLE metadata (dbname VARCHAR(64) PRIMARY KEY);
INSERT INTO metadata VALUES ('uslims3_Local'), ('uslims3_Set'), ('uslims3_Keep');
