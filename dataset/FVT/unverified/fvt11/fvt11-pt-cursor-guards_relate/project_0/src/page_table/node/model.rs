use aster_common::x86_64;
use vstd::prelude::*;
use vstd::arithmetic::power2::*;
use vstd::bits::*;

use vstd_extra::prelude::*;
use aster_common::prelude::*;
use aster_common::x86_64::mm;
use vstd_extra::array_ptr;
use vstd_extra::ghost_tree;

verus! {

pub const NR_ENTRIES: usize = 512;

pub const NR_LEVELS: usize = 4;

pub const PAGE_SIZE: usize = 4096;

pub const BASE_PAGE_SIZE: usize = 4096;

impl PageTableNodeValue {
    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    #[verifier::external_body]
    pub fn write_pte(
        Tracked(value): Tracked<&mut Self>,
        ptr: ArrayPtr<PageTableEntry, NR_ENTRIES>,
        index: usize,
        entry: PageTableEntry,
    )
    {
        let tracked mut perms = value.perms.tracked_unwrap();
        ptr.overwrite(Tracked(&mut perms), index, entry);
    }

    #[cfg(FALSE)]
    #[rustc_allow_incoherent_impl]
    pub fn drop(Tracked(value): Tracked<Self>, ptr: ArrayPtr<PageTableEntry, NR_ENTRIES>)
    {
        ptr.free(Tracked(value.perms.tracked_unwrap()));
    }
}

#[cfg(FALSE)]
pub fn pt_node_write_pte(
    Tracked(node): Tracked<&mut PageTableNodeModel>,
    arr_ptr: ArrayPtr<PageTableEntry, NR_ENTRIES>,
    index: usize,
    entry: PageTableEntry,
)
{
    PageTableNodeValue::write_pte(Tracked(&mut node.inner.value), arr_ptr, index, entry);
}

#[cfg(FALSE)]
pub fn pt_node_free(
    Tracked(node): Tracked<PageTableNodeModel>,
    ptr: ArrayPtr<PageTableEntry, NR_ENTRIES>,
)
{
    PageTableNodeValue::drop(Tracked(node.inner.value), ptr);
    assert(!node@.value.is_locked) by { admit() };
}

} // verus!
