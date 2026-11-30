-- Issue #16, stage 0: map an IdP identity (issuer, subject) to a finance member.
-- The campus OIDC IdP is the only source of human identity and the app creates
-- no users. The pair (issuer, subject) is the identity and belongs to exactly
-- one member. A member may hold many rows (a provider switch adds one), two
-- members may share an issuer, and one member may hold two subjects from the
-- same issuer: there is deliberately NO UNIQUE (member_id, issuer) (Q4=a).
--
-- Moving an identity is DELETE + INSERT, never an in-place rewrite, so the app
-- role gets no UPDATE grant. `members` gains DELETE for stage 2's removal of an
-- empty duplicate member; the foreign key (NO ACTION) still blocks deleting a
-- member while any identity row points at it.
CREATE TABLE member_identities (
  member_id bigint NOT NULL REFERENCES members(id),
  issuer    text   NOT NULL CHECK (length(btrim(issuer)) > 0),
  subject   text   NOT NULL CHECK (length(btrim(subject)) > 0),
  PRIMARY KEY (issuer, subject)
);

CREATE INDEX ON member_identities (member_id);

GRANT SELECT, INSERT, DELETE ON member_identities TO labapp;
GRANT DELETE ON members TO labapp;
