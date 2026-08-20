pub mod impls;
pub mod model;
pub mod specs;

use core::{mem::ManuallyDrop, mem::size_of, cell::UnsafeCell};
use model::MetaSlotModel;
use vstd::{prelude::*, cell::*, atomic::*, atomic_ghost::*};
use crate::page::Page;
use crate::common::*;

verus! {

/// Represents the usage of a page.
#[repr(u8)]
#[derive(Debug, PartialEq, Clone, Copy)]
pub enum PageUsage {
    // The zero variant is reserved for the unused type. Only an unused page
    // can be designated for one of the other purposes.
    #[allow(dead_code)]
    Unused = 0,
    /// The page is reserved or unusable. The kernel should not touch it.
    #[allow(dead_code)]
    Reserved = 1,

    /// The page is used as a frame, i.e., a page of untyped memory.
    Frame = 32,

    /// The page is used by a page table.
    PageTable = 64,
    /// The page stores metadata of other pages.
    Meta = 65,
    /// The page stores the kernel such as kernel code, data, etc.
    Kernel = 66,
}

} // verus!

verus! {
/// # Define of the `PageUsage` to `u8` conversion.
///
/// Note: Verus currently does not support `num_derive::FromPrimitive`, so we define the conversion manually.
impl PageUsage {
    pub open spec fn as_u8_spec(&self) -> int 
    {
        match self {
            Self::Unused => 0,
            Self::Reserved => 1,
            Self::Frame => 32,
            Self::PageTable => 64,
            Self::Meta => 65,
            Self::Kernel => 66,
        }
    }
    
    #[cfg(FALSE)]
    pub fn as_u8(&self) -> (res: u8)
    {
        match self {
            Self::Unused => 0,
            Self::Reserved => 1,
            Self::Frame => 32,
            Self::PageTable => 64,
            Self::Meta => 65,
            Self::Kernel => 66,
        }
    }
}
} // verus!

verus! {

use model::{ActualUsage, MetaSlotState};

#[allow(non_camel_case_types)]
struct_with_invariants! {

#[repr(C, align(16))]
pub struct MetaSlot {
    /// The metadata of the page.
    ///
    /// It is placed at the beginning of a slot because:
    ///  - the implementation can simply cast a `*const MetaSlot`
    ///    to a `*const PageMeta` for manipulation;
    ///  - the subsequent fields can utilize the end padding of the
    ///    the inner union to save space.
    pub _inner: PCell<MetaSlotInner>,
    /// To store [`PageUsage`].
    pub usage: AtomicU8<_, ActualUsage, _>,
    pub ref_count: PAtomicU32,
}

pub open spec fn wf(&self) -> bool {
    invariant on usage with (_inner) is (v: u8, g: ActualUsage) {
        &&& match g {
            ActualUsage::Unused(perm) => {
                &&& v == 0
                &&& perm.id() == _inner.id()  // From fvt3 relate guide: perm.id() must match _inner.id()
                &&& perm.is_uninit()          // From fvt3 relate guide: perm must be uninit for Unused
            },
            ActualUsage::Used(usage) => {
                &&& v == usage.as_u8_spec()   // From fvt3 relate guide: v must equal numeric mapping
                &&& v != 0                    // From fvt3 relate guide: v must be non-zero for Used
            }
        }
    }
}

}
} // verus!

verus! {
impl MetaSlot {
    pub open spec fn id(&self) -> u64;

    // A type invariant is a rule that must always be true for a type's valid objects.
    pub open spec fn invariant_id(&self) -> bool {
        &&& self.id() % META_SLOT_SIZE == 0  // Alignment requirement from fvt3 relate guide
        &&& self.id() >= FRAME_METADATA_RANGE.start  // Lower bound from fvt3 relate guide
        &&& self.id() < FRAME_METADATA_RANGE.start + MAX_NR_PAGES * META_SLOT_SIZE as u64 // Upper bound from fvt3 relate guide
    }

    pub open spec fn inv(&self) -> bool {
        &&& self.invariant_id()
        &&& self.wf()
    }

    // The real struct and the tracked struct are interrelated
    pub open spec fn relate(&self, state: &MetaSlotModel) -> bool {
        &&& self.inv()
        &&& state.inv()
        &&& state.address == ((self.id() as int - FRAME_METADATA_RANGE.start as int) * 256) as Paddr  // Address mapping from fvt3 relate guide
        &&& self.ref_count.id() == state.ref_count_perm@.id()  // Ref count permission ID consistency from fvt3 relate guide
        &&& state.state != MetaSlotState::Unused ==> {
            state.inner_perm.unwrap()@.id() == self._inner.id()
        }
    }

    pub open spec fn inv_relate(&self, model: &MetaSlotModel) -> bool {
        &&& self.inv()
        &&& self.relate(model)
    }

}
    
} // verus!

verus! {

pub union MetaSlotInner {
    _frame: ManuallyDrop<FrameMeta>,
    _pt: ManuallyDrop<PageTablePageMeta>,
    _others: [u8; 0],
}

}

verus! {
/// All page metadata types must implemented this sealed trait,
/// which ensures that each fields of `PageUsage` has one and only
/// one metadata type corresponding to the usage purpose. Any user
/// outside this module won't be able to add more metadata types
/// and break assumptions made by this module.
///
/// If a page type needs specific drop behavior, it should specify
/// when implementing this trait. When we drop the last handle to
/// this page, the `on_drop` method will be called.
pub trait PageMeta: Sync + Sized {
    #[cfg(FALSE)]
    fn on_drop(page: &mut Page<Self>);
    #[cfg(FALSE)]
    fn get_usage() -> (res: PageUsage);
    #[cfg(FALSE)]
    fn default() -> (res: Self);
}

}

verus! {

#[repr(C)]
#[derive(Debug)]
pub struct FrameMeta {
    // If not doing so, the page table metadata would fit
    // in the front padding of meta slot and make it 12 bytes.
    // We make it 16 bytes. Further usage of frame metadata
    // is welcome to exploit this space.
    _unused_for_layout_padding: [u8; 8],
}

pub type PagingLevel = u8;

#[repr(C)]
pub struct PageTablePageMetaInner {
    pub level: PagingLevel,
    pub nr_children: u16,
}

/// The metadata of any kinds of page table pages.
/// Make sure the the generic parameters don't effect the memory layout.
#[repr(C)]
pub struct PageTablePageMeta
{
    pub lock: PAtomicU8,
    pub inner: PCell<PageTablePageMetaInner>,
}

} // verus!

verus! {

impl Default for FrameMeta {
    fn default() -> (res: Self)
    {
        Self {
            _unused_for_layout_padding: [0; 8],
        }
    }
}
} // verus!

verus! {
impl Default for PageTablePageMetaInner {
    fn default() -> (res: Self)
    {
        Self {
            level: 0,
            nr_children: 0,
        }
    }
}
} // verus!

verus! {
impl Default for PageTablePageMeta {
    fn default() -> (res: Self)
    {
        let (lock, Tracked(lock_perm)) = PAtomicU8::new(0);
        let (inner, Tracked(inner_perm)) = PCell::new(PageTablePageMetaInner::default());

        Self {
            lock,
            inner,
        }
    }
}

} // verus!