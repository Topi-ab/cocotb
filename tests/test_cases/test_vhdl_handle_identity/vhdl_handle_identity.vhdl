-- Copyright cocotb contributors
-- Licensed under the Revised BSD License, see LICENSE for details.
-- SPDX-License-Identifier: BSD-3-Clause

-- Objects reachable through every way the VHDL implementations build a full
-- name: ports and signals, a component instance, a generate block and records.
-- Basic identifiers are written in mixed case on purpose. Extended identifiers
-- that differ only in case, or in the number of backslashes, are distinct
-- objects, each with its own value, so that a lookup that gives another object
-- shows; so are the children of regions whose names differ only in case.

library ieee;
use ieee.std_logic_1164.all;

package vhdl_handle_identity_pkg is
    type rec_t is record
        field_a : std_logic;
        field_b : std_logic_vector(3 downto 0);
    end record rec_t;
    -- fields with extended names, two that differ only in the number of
    -- backslashes, and one with a '.' in it
    type ext_rec_t is record
        \f\      : std_logic_vector(3 downto 0);
        \g\\h\   : std_logic_vector(3 downto 0);
        \g\\\\h\ : std_logic_vector(3 downto 0);
        \f.x\    : std_logic_vector(3 downto 0);
    end record ext_rec_t;
    -- a record with a record in it
    type nest_rec_t is record
        \in\ : ext_rec_t;
    end record nest_rec_t;
    -- a record with a record with a record in it, and a record field whose
    -- name with a backslash written once is the path to the inner one
    type deep_rec_t is record
        \x\       : nest_rec_t;
        \x\\.\\in\ : ext_rec_t;
    end record deep_rec_t;
end package vhdl_handle_identity_pkg;

library ieee;
use ieee.std_logic_1164.all;

entity vhdl_handle_identity_sub is
    port (
        a : in  std_logic;
        y : out std_logic
    );
end entity vhdl_handle_identity_sub;

architecture rtl of vhdl_handle_identity_sub is
    signal sub_sig : std_logic;
    signal g       : std_logic := '0';  -- also declared in U_Sub
begin
    sub_sig <= a;
    y       <= not sub_sig;

    -- a generate with the name of the instance u_sub in another case
    U_Sub : for i in 0 to 1 generate
        signal g : std_logic := '1';
    begin
    end generate;
end architecture rtl;

library ieee;
use ieee.std_logic_1164.all;
use work.vhdl_handle_identity_pkg.all;

entity vhdl_handle_identity is
    port (
        data_in : in  std_logic_vector(7 downto 0);
        q       : out std_logic
    );
end entity vhdl_handle_identity;

architecture rtl of vhdl_handle_identity is
    component vhdl_handle_identity_sub is
        port (
            a : in  std_logic;
            y : out std_logic
        );
    end component vhdl_handle_identity_sub;

    signal Mixed_Case : std_logic;
    signal rec_sig    : rec_t;
    -- extended identifiers: each has its own value, so that a lookup that
    -- reaches another object shows
    subtype id_t is std_logic_vector(3 downto 0);
    -- differ only in case
    signal \Ext_Sig\  : id_t := x"1";
    signal \ext_sig\  : id_t := x"2";
    -- with a backslash (written twice) in them
    signal \Back\\Slash\ : id_t := x"3";
    signal \back\\slash\ : id_t := x"4";
    signal \Back\\slash\ : id_t := x"5";  -- differs only after the backslash
    -- differ only in the number of backslashes
    signal \p\\q\     : id_t := x"6";
    signal \p\\\\q\ : id_t := x"7";
    -- with a ':' in it
    signal \a:b\ : id_t := x"D";
    -- two-dimensional array with an extended name, every element different
    -- from its neighbours
    type arr2d_t is array (0 to 1, 0 to 1) of std_logic;
    signal \A\\B\ : arr2d_t := (('0', '1'), ('1', '0'));
    -- the same, with dimensions of different lengths, and two backslashes and
    -- a ')' in its name
    type arr2x3_t is array (0 to 1, 0 to 2) of std_logic;
    signal \C\\D\\)\ : arr2x3_t := (('0', '1', '0'), ('1', '0', '1'));
    -- records with a short basic name, a long extended name and a backslash
    -- in the name, with two-dimensional fields with a basic and an extended
    -- name, every element different from the one in the other row
    type rec2d_t is record
        m      : arr2x3_t;
        \M\\x\ : arr2x3_t;
    end record rec2d_t;
    signal r : rec2d_t := (
        m      => (('0', '1', '0'), ('1', '0', '1')),
        \M\\x\ => (('1', '1', '0'), ('0', '0', '1')));
    signal \R2_Long_Name\ : rec2d_t := (
        m      => (('1', '0', '0'), ('0', '1', '1')),
        \M\\x\ => (('0', '0', '1'), ('1', '1', '0')));
    signal \R\\y\ : rec2d_t := (
        m      => (('1', '1', '1'), ('0', '0', '0')),
        \M\\x\ => (('0', '1', '1'), ('1', '0', '0')));
    -- a record in a record with a backslash in its name, with
    -- two-dimensional fields with a '.' and a backslash in their names
    type rec2d_ext_t is record
        \m.x\  : arr2x3_t;
        \I\\n\ : arr2x3_t;
    end record rec2d_ext_t;
    type rec2d_nest_t is record
        \O\\p\ : rec2d_ext_t;
    end record rec2d_nest_t;
    signal nr : rec2d_nest_t := (
        \O\\p\ => ((('1', '0', '1'), ('0', '1', '0')),
                   (('0', '0', '0'), ('1', '1', '1'))));
    -- records with a basic and an extended name, with extended field names
    signal rx      : ext_rec_t := (x"1", x"2", x"3", x"4");
    signal \X_Rec\ : ext_rec_t := (x"5", x"6", x"7", x"8");
    -- a name that is written \X_Rec\.\f\ with a backslash written once,
    -- as the field \f\ of \X_Rec\
    signal \X_Rec\\.\\f\ : id_t := x"9";
    signal \N\ : nest_rec_t := (\in\ => (x"1", x"2", x"3", x"4"));
    -- records whose names differ only in the number of backslashes
    signal \R\\x\   : rec_t := ('0', x"1");
    signal \R\\\\x\ : rec_t := ('1', x"2");
    -- only looked up in other spellings than the source one
    signal First_Other : std_logic;
begin
    Mixed_Case    <= data_in(1);
    First_Other   <= data_in(3);
    rec_sig.field_a <= data_in(2);
    rec_sig.field_b <= data_in(7 downto 4);

    u_sub : component vhdl_handle_identity_sub
        port map (
            a => data_in(0),
            y => q
        );

    -- only looked up in other spellings than the source one
    u_other : component vhdl_handle_identity_sub
        port map (
            a => data_in(1),
            y => open
        );

    gen : for i in 0 to 1 generate
        signal g_sig : std_logic;
    begin
        g_sig <= data_in(i);
    end generate gen;

    -- only looked up in other spellings than the source one
    gen_b : for i in 0 to 1 generate
        signal g_sig : std_logic;
    begin
        g_sig <= data_in(i + 2);
    end generate gen_b;

    -- regions with extended names that differ only in case, with the same
    -- names in them (also a generate), in a block of their own so that they
    -- can be iterated without iterating the toplevel
    Twins : block
    begin
        \Blk\ : block
            signal B_Sig : id_t := x"A";
            signal br    : rec_t := ('0', x"A");
            signal \Sig\ : std_logic := '0';  -- only in \Blk\
        begin
            tg : for i in 0 to 1 generate
                signal T_Sig : id_t := x"A";
            begin
            end generate;
        end block;

        \BLK\ : block
            signal B_Sig : id_t := x"B";
            signal br    : rec_t := ('1', x"B");
        begin
            tg : for i in 0 to 1 generate
                signal T_Sig : id_t := x"B";
            begin
            end generate;
        end block;

        \blk\ : block
            signal B_Sig : id_t := x"C";
            signal br    : rec_t := ('1', x"C");
        begin
            tg : for i in 0 to 1 generate
                signal T_Sig : id_t := x"C";
            begin
            end generate;
        end block;
    end block;

    -- records whose fields have the full names of other fields with a
    -- backslash written once, in a block of their own so that they can be
    -- iterated without iterating the toplevel
    Rec_Blk : block
        signal \N\       : nest_rec_t := (\in\ => (x"1", x"2", x"3", x"4"));
        signal \N\\.\\in\ : ext_rec_t := (x"5", x"6", x"7", x"8");
        -- positional: NVC does not take the field name \x\\.\\in\ in an
        -- aggregate
        signal dp        : deep_rec_t := (
            (\in\ => (x"9", x"A", x"B", x"C")), (x"D", x"E", x"F", x"0"));
    begin
    end block;

    -- a region with a basic name and two extended names in it that differ only
    -- in case
    Plain_Blk : block
        signal \foo\ : id_t := x"8";
        signal \FOO\ : id_t := x"9";
    begin
    end block;

    -- generates with extended labels that differ only in case
    \Gen\ : for i in 0 to 1 generate
        signal G_Sig : std_logic := '0';
    begin
    end generate;

    \GEN\ : for i in 0 to 1 generate
        signal G_Sig : id_t := x"E";
    begin
    end generate;

    -- generates with extended labels with a backslash in them, that differ
    -- only in the number of backslashes
    \G\\X\ : for i in 0 to 1 generate
        signal X_Sig : std_logic := '1';
    begin
    end generate;

    \G\\\\X\ : for i in 0 to 1 generate
        signal X_Sig : std_logic := '0';
    begin
    end generate;

    -- a generate with an extended label in lower case
    \gl\ : for i in 0 to 1 generate
        signal S : id_t := x"F";
    begin
    end generate;

    -- a generate with an extended label with a '(' in it
    \a(b\ : for i in 0 to 1 generate
        signal P_Sig : std_logic := '1';
    begin
    end generate;
end architecture rtl;
